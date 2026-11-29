"""プロジェクトごとの「need の型・リンク・フィールド」の定義（スキーマ）を読み取るモジュールです。

なぜスキーマを読む必要があるのか
--------------------------------
sphinx-needs では、need の型（例：``swreq``）やリンクの種類（例：``refines``）、
独自のフィールド（例：``layer``）を、プロジェクトごとに自由に決められます。
もとになった rp2040-temp-monitor の実装では、これらをコードに直接書いていました（決め打ち）。
それだと、別のプロジェクトでは型の名前が違うだけで使えなくなってしまいます。

そこでこのモジュールでは、定義を次の2か所から読み取ります。

1. **needs.json の needs_schema**（必ず使います）
   sphinx-needs 8 以降の needs.json には、各フィールドが「リンクなのか」「追加の
   フィールドなのか」を表す ``field_type`` が入っています。これだけで、リンクの種類と
   独自のフィールドが分かります。
2. **ubproject.toml**（あれば使います）
   needs.json には「取り得る値の一覧（列挙値）」や「リンクの向きの呼び名」が入っていません。
   ubproject.toml があれば、そこから補います。なくても動きます。
"""
from __future__ import annotations

import dataclasses
import difflib
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

# -----------------------------------------------------------------------------
# 定数
# -----------------------------------------------------------------------------

#: sphinx-needs が最初から持っているリンクです。
#: プロジェクトが定義したリンクと区別して表示するために使います。
BUILTIN_LINKS: frozenset[str] = frozenset({"links", "parent_needs"})

#: sphinx-needs が自分で追加する「追加フィールド」の説明文は、この言葉で始まります。
#: （例："Added by service github-issues"）。利用者が定義したフィールドと見分けるために使います。
BUILTIN_FIELD_DESCRIPTION_PREFIXES: tuple[str, ...] = (
    "Added by service",
    "Added for needgantt",
)

#: 説明文がないときの予備として、sphinx-needs の組み込みの追加フィールド名も持っておきます。
#: sphinx-needs 8.0 の出力に含まれていたものです。
BUILTIN_FIELD_NAMES: frozenset[str] = frozenset({
    "avatar", "closed_at", "completion", "created_at", "duration", "id_prefix",
    "max_amount", "max_content_lines", "params", "prefix", "query", "service",
    "specific", "updated_at", "url", "url_postfix", "user",
})


# -----------------------------------------------------------------------------
# データの入れ物
# -----------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class NeedType:
    """need の型 1 つ分の情報です。

    Attributes:
        name: 型の名前です。原稿のディレクティブ名と同じで、needs.json の ``type`` に入る値です
            （例：``"swreq"``）。
        title: 人が読むための表示名です（例：``"ソフトウェア要件"``）。
        prefix: ID の接頭辞です（例：``"SWR_"``）。ubproject.toml がないと分からないので、
            そのときは ``None`` になります。
    """

    name: str
    title: str
    prefix: str | None = None


@dataclasses.dataclass(frozen=True)
class LinkType:
    """リンク（need どうしのつながり）の種類 1 つ分の情報です。

    sphinx-needs のリンクには向きがあります。たとえば ``SWR_001`` に
    ``:refines: SYS_001`` と書くと、SWR_001 から SYS_001 へ向かうリンクになります。
    このとき sphinx-needs は、SYS_001 の側にも ``refines_back`` という
    逆向きのリンク（逆リンク）を自動で作ってくれます。

    Attributes:
        name: リンクのフィールド名です（例：``"refines"``）。
        outgoing: 出ていく向きの呼び名です（例：``"refines"``）。
        incoming: 入ってくる向きの呼び名です（例：``"refined by"``）。
        builtin: sphinx-needs が最初から持っているリンクなら ``True`` です。
    """

    name: str
    outgoing: str
    incoming: str
    builtin: bool = False

    @property
    def back_field(self) -> str:
        """逆リンクが入っているフィールド名を返します（例：``"refines_back"``）。"""
        return f"{self.name}_back"


@dataclasses.dataclass(frozen=True)
class FieldInfo:
    """プロジェクトが定義したフィールド 1 つ分の情報です。

    Attributes:
        name: フィールド名です（例：``"layer"``）。
        description: フィールドの説明です。
        enum: 取り得る値の一覧です。ubproject.toml に書いてあるときだけ分かるので、
            分からないときは ``None`` です。
    """

    name: str
    description: str = ""
    enum: tuple[str, ...] | None = None


@dataclasses.dataclass(frozen=True)
class ProjectSchema:
    """プロジェクトのスキーマ全体です。

    Attributes:
        types: 型の名前 → 型の情報。
        links: リンクの名前 → リンクの情報。
        fields: フィールド名 → フィールドの情報（``status`` と、プロジェクトが追加したもの）。
        sources: どこから読み取ったか（``"needs.json"``、``"ubproject.toml"``）。
    """

    types: dict[str, NeedType]
    links: dict[str, LinkType]
    fields: dict[str, FieldInfo]
    sources: tuple[str, ...] = ()


class SchemaError(ValueError):
    """スキーマを読み取れなかったときのエラーです（ubproject.toml の書き間違いなど）。"""


class UnknownNameError(ValueError):
    """存在しない型・リンク・フィールドの名前が指定されたときのエラーです。

    メッセージには、使える名前の一覧と、綴りが近い候補を入れます。
    AI がこのメッセージを読んで、すぐに正しい名前で呼び直せるようにするためです。
    """


# -----------------------------------------------------------------------------
# needs.json からの読み取り
# -----------------------------------------------------------------------------

def schema_from_needs_json(version_data: Mapping[str, Any]) -> ProjectSchema:
    """needs.json の「版ごとのデータ」から、スキーマを組み立てます。

    Args:
        version_data: needs.json の ``versions`` の中の 1 つの版です。
            ``needs`` と、（sphinx-needs 8 以降なら）``needs_schema`` を含みます。

    Returns:
        組み立てたスキーマです。
    """
    needs: Mapping[str, Mapping[str, Any]] = version_data.get("needs", {})
    properties: Mapping[str, Mapping[str, Any]] = (
        version_data.get("needs_schema", {}).get("properties", {})
    )

    # --- 型：実際に使われている need から集めます ---------------------------------
    # needs_schema には型の一覧が入っていないので、need 1 件ずつの type を見ます。
    # 表示名は type_name（sphinx-needs が入れてくれる表示名）を使います。
    types: dict[str, NeedType] = {}
    for need in needs.values():
        name: str = str(need.get("type", ""))
        if name and name not in types:
            types[name] = NeedType(name=name, title=str(need.get("type_name") or name))

    # --- リンクとフィールド ------------------------------------------------------
    if properties:
        links = _links_from_properties(properties)
        fields = _fields_from_properties(properties)
    else:
        # needs_schema がない古い needs.json のための予備の方法です。
        # 「xxx と xxx_back の両方がある」フィールドを、リンクとみなします。
        links = _links_from_need_keys(needs.values())
        fields = {}

    return ProjectSchema(types=types, links=links, fields=fields, sources=("needs.json",))


def _links_from_properties(properties: Mapping[str, Mapping[str, Any]]) -> dict[str, LinkType]:
    """needs_schema のうち、field_type が "links" のものをリンクとして取り出します。"""
    links: dict[str, LinkType] = {}
    for name, prop in properties.items():
        if prop.get("field_type") == "links":
            # 呼び名はまだ分からないので、仮に「名前」と「名前_back」にしておきます。
            # ubproject.toml があれば、あとで本当の呼び名に置き換えます。
            links[name] = LinkType(
                name=name,
                outgoing=name,
                incoming=f"{name}_back",
                builtin=name in BUILTIN_LINKS,
            )
    return links


def _fields_from_properties(properties: Mapping[str, Mapping[str, Any]]) -> dict[str, FieldInfo]:
    """needs_schema から、プロジェクトが使うフィールドを取り出します。

    取り出すのは次の2種類です。

    - ``status``：sphinx-needs の基本のフィールドですが、多くのプロジェクトで
      承認状態などに使うので、特別に含めます。
    - field_type が ``"extra"`` のもの：プロジェクトが追加したフィールドです。
      ただし、sphinx-needs が自分で追加した組み込みのもの（説明文で見分けます）は除きます。
    """
    fields: dict[str, FieldInfo] = {}
    if "status" in properties:
        fields["status"] = FieldInfo(
            name="status",
            description=str(properties["status"].get("description") or "ステータス"),
        )
    for name, prop in properties.items():
        if prop.get("field_type") != "extra":
            continue
        description: str = str(prop.get("description") or "")
        if _is_builtin_field(name, description):
            continue
        fields[name] = FieldInfo(name=name, description=description)
    return fields


def _is_builtin_field(name: str, description: str) -> bool:
    """sphinx-needs が自分で追加したフィールドかどうかを判定します。

    説明文が組み込みの決まり文句で始まっていれば組み込みです。
    説明文が空のときは、組み込みのフィールド名の一覧と照らし合わせます。
    （利用者が ``url`` という名前のフィールドを自分で定義した場合も、説明文があれば
    利用者のものとして扱えるように、名前だけでは判定しません）
    """
    if description:
        return description.startswith(BUILTIN_FIELD_DESCRIPTION_PREFIXES)
    return name in BUILTIN_FIELD_NAMES


def _links_from_need_keys(needs: Iterable[Mapping[str, Any]]) -> dict[str, LinkType]:
    """need のキーから、リンクらしいフィールドを推測します（古い needs.json 用）。"""
    links: dict[str, LinkType] = {}
    for need in needs:
        for key in need:
            if key.endswith("_back") and key[: -len("_back")] in need:
                name: str = key[: -len("_back")]
                links.setdefault(
                    name,
                    LinkType(name, name, key, builtin=name in BUILTIN_LINKS),
                )
    return links


# -----------------------------------------------------------------------------
# ubproject.toml での補足
# -----------------------------------------------------------------------------

def merge_ubproject(schema: ProjectSchema, path: Path) -> ProjectSchema:
    """ubproject.toml の ``[needs]`` を読み、スキーマに情報を足します。

    sphinx-needs の TOML 設定には、新しい書き方と古い書き方があります。どちらにも対応します。

    - 新しい書き方：``[[needs.types]]``、``[needs.fields.<名前>]``、``[needs.links.<名前>]``
    - 古い書き方：``needs.extra_options``（フィールド名の一覧）、``needs.extra_links``

    Args:
        schema: needs.json から組み立てたスキーマです。
        path: ubproject.toml のパスです。

    Returns:
        情報を足した新しいスキーマです（元のスキーマは変更しません）。

    Raises:
        FileNotFoundError: ファイルがないとき。
        SchemaError: TOML として読めないとき。
    """
    if not path.is_file():
        raise FileNotFoundError(f"ubproject.toml が見つかりません: {path}")
    try:
        config: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise SchemaError(f"{path} を TOML として読めませんでした: {exc}") from exc

    needs_config: Mapping[str, Any] = config.get("needs", {})

    # 元の辞書を書き換えないよう、コピーしてから足していきます。
    types: dict[str, NeedType] = dict(schema.types)
    links: dict[str, LinkType] = dict(schema.links)
    fields: dict[str, FieldInfo] = dict(schema.fields)

    # --- 型：表示名と接頭辞 --------------------------------------------------------
    for entry in needs_config.get("types", []):
        name = str(entry.get("directive", ""))
        if not name:
            continue
        types[name] = NeedType(
            name=name,
            title=str(entry.get("title") or (types[name].title if name in types else name)),
            prefix=entry.get("prefix"),
        )

    # --- リンク：向きの呼び名（新しい書き方） ---------------------------------------
    for name, entry in needs_config.get("links", {}).items():
        links[name] = LinkType(
            name=name,
            outgoing=str(entry.get("outgoing") or name),
            incoming=str(entry.get("incoming") or f"{name}_back"),
            builtin=name in BUILTIN_LINKS,
        )
    # --- リンク：古い書き方（extra_links） -----------------------------------------
    for entry in needs_config.get("extra_links", []):
        name = str(entry.get("option", ""))
        if name:
            links[name] = LinkType(
                name=name,
                outgoing=str(entry.get("outgoing") or name),
                incoming=str(entry.get("incoming") or f"{name}_back"),
                builtin=name in BUILTIN_LINKS,
            )

    # --- フィールド：説明と列挙値（新しい書き方） ------------------------------------
    for name, entry in needs_config.get("fields", {}).items():
        enum_values = (entry.get("schema") or {}).get("enum")
        previous: FieldInfo | None = fields.get(name)
        fields[name] = FieldInfo(
            name=name,
            description=str(entry.get("description") or (previous.description if previous else "")),
            enum=tuple(str(v) for v in enum_values) if enum_values else None,
        )
    # --- フィールド：古い書き方（extra_options） -------------------------------------
    for entry in needs_config.get("extra_options", []):
        # 文字列だけのときと、{name = ..., description = ...} の表のときがあります。
        name = entry if isinstance(entry, str) else str(entry.get("name", ""))
        if name and name not in fields:
            description = "" if isinstance(entry, str) else str(entry.get("description", ""))
            fields[name] = FieldInfo(name=name, description=description)

    return ProjectSchema(
        types=types,
        links=links,
        fields=fields,
        sources=(*schema.sources, "ubproject.toml"),
    )


# -----------------------------------------------------------------------------
# 名前の確認
# -----------------------------------------------------------------------------

def require_name(
    kind: str,
    name: str,
    candidates: Iterable[str],
    place: str = "このプロジェクト",
) -> str:
    """名前が候補の中にあるかを確かめ、なければ分かりやすいエラーにします。

    Args:
        kind: エラーメッセージに使う種類の名前です（例：``"need の型"``）。
        name: 確かめる名前です。
        candidates: 使える名前の一覧です。
        place: 名前を探した場所です。メッセージの「〜にありません」に入ります
            （例：規則の id なら ``"設定ファイル"``）。

    Returns:
        確かめた名前（そのまま返します）。

    Raises:
        UnknownNameError: 候補の中にないとき。使える名前と、綴りが近い候補を添えます。
    """
    available: list[str] = sorted(candidates)
    if name in available:
        return name
    close: list[str] = difflib.get_close_matches(name, available, n=3, cutoff=0.5)
    hint: str = f"近い候補: {', '.join(close)}。" if close else ""
    raise UnknownNameError(
        f"{kind}「{name}」は{place}にありません。"
        f"使えるもの: {', '.join(available) or '（なし）'}。{hint}"
    )
