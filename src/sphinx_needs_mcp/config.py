"""設定ファイル（sphinx-needs-mcp.toml）を読み込むモジュールです。

設定ファイルには、4 種類のことを書きます。どれも書かなくてかまいません。

1. **網羅の規則（[[rules]]）**
   「承認済みのソフトウェア要件は、検証ケースから参照されていること」のような決まりです。
   check_rules ツールが、この決まりを守っていない need と、その理由を返します。
2. **注目するもの（[watch]）**
   値が入っていたら知らせてほしいフィールド（TBD など）や、件数の内訳を出したいフィールドです。
   status_report ツールの結果に足されます。
3. **コードのタグ（[code]）**
   コードのコメントに書いた ``@satisfies SWR_001`` のような印（トレースタグ）を読むための設定です。
   どのフォルダのどのファイルを読むか、どの名前のタグを読むかを書きます。
   get_need・impact・needs_in_code ツールと、規則の ``code`` の条件で使います。
4. **観点マトリクス（[[matrices]]）**
   「行 × 列」のすべての組み合わせを考えたかを確かめる表です（例：インタフェース × ガイドワード）。
   check_matrices ツールが、セルの need がない組み合わせ（穴）や、埋まっていないセルを返します。

書き方の例::

    [[rules]]
    id = "approved-swreq-is-verified"
    description = "承認済みのソフトウェア要件は、検証ケースから参照されていること"
    select = { type = "swreq", status = "approved" }
    require = { incoming = "verifies", linked_type = "swverif" }

    [watch]
    fields = ["tbd_items", "open_params"]

    [[watch.breakdowns]]
    type = "swverif"
    field = "environment"

    [code]
    paths = ["src"]

    [[matrices]]
    id = "interface-x-guideword"
    rows = { select = { type = "swif" }, link = "concerns" }
    columns = { field = "guideword" }
    cells = { type = "swvp" }
    filled = { any_of = [{ incoming = "verifies" }, { field = "rationale" }] }

なぜ needs_warnings（conf.py）をそのまま読まないのか
------------------------------------------------------
sphinx-needs の needs_warnings は、Python の式（フィルタ文字列）や関数で書きます。
それを読むには式を実行（eval）するしかなく、MCP サーバーの中で任意の式を実行するのは
安全ではありません。そこで、この設定ファイルでは「実行しなくても意味が分かる」形で
規則を書くようにしています。

このモジュールでは、書き方（形）が正しいかだけを確かめます。
型やリンクの名前が本当にプロジェクトにあるかは、needs.json と照らし合わせる必要があるので、
規則を調べるとき（rules.py）に確かめます。
"""
from __future__ import annotations

import dataclasses
import difflib
import re
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal

#: 設定ファイルの既定の名前です。サーバーを起動したフォルダにこの名前のファイルがあれば読みます。
DEFAULT_CONFIG: Path = Path("sphinx-needs-mcp.toml")

#: [code] で extensions を省略したときに読むファイルの拡張子です（C のソースとヘッダー）。
DEFAULT_CODE_EXTENSIONS: tuple[str, ...] = (".c", ".h")

#: [code] で tags を省略したときに読むタグの名前です（コメントには ``@satisfies`` と書きます）。
DEFAULT_CODE_TAGS: tuple[str, ...] = ("satisfies",)

#: [code] で id_pattern を省略したときの「ID の形」です（正規表現で書いています）。
#: 「大文字で始まり、最後が _ と数字」の形（SWR_001、SWE_REQ_12 など）に当てはまります。
#: rp2040-temp-monitor の metadata_lint.py の形（``[A-Z][A-Z0-9]*_[0-9]+``）を、
#: 途中に _ が入る ID も読めるように少し広げたものです。
DEFAULT_ID_PATTERN: str = r"[A-Z][A-Z0-9_]*_[0-9]+"

#: タグの名前として使える形です（Doxygen の命令の名前と同じく、英字・数字・_ だけ）。
_TAG_NAME_RE: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


# -----------------------------------------------------------------------------
# データの入れ物
# -----------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Selector:
    """規則を当てはめる need の選び方（select）です。

    書いた条件は、すべて「かつ（AND）」で組み合わせます。何も書かなければ全件が対象です。

    Attributes:
        types: この型の need だけを選びます（どれか 1 つに当てはまればよい）。
        statuses: このステータスの need だけを選びます（どれか 1 つに当てはまればよい）。
        exclude_statuses: このステータスの need は選びません（例：``obsolete`` を外す）。
        where: フィールド名 → 値の候補。値がどれか 1 つに当てはまる need だけを選びます。
    """

    types: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ()
    exclude_statuses: tuple[str, ...] = ()
    where: Mapping[str, tuple[str, ...]] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class LinkRequirement:
    """「リンクが何本以上あること」という条件です。

    Attributes:
        direction: ``"incoming"``（この need に向かってくるリンク）か、
            ``"outgoing"``（この need から出ているリンク）です。
        link: リンクの名前です（例：``"verifies"``）。
        min_count: 最低限必要な本数です（1 以上）。
        linked_types: 相手の need の型を限ります（例：検証ケースからの verifies だけを数える）。
            空なら、どの型でも数えます。
    """

    direction: Literal["incoming", "outgoing"]
    link: str
    min_count: int = 1
    linked_types: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class FieldRequirement:
    """「フィールドに値が入っていること（または空であること）」という条件です。

    Attributes:
        field: フィールド名です（例：``"tbd_items"``）。
        empty: ``True`` なら「空であること」、``False`` なら「値が入っていること」を求めます。
    """

    field: str
    empty: bool = False


@dataclasses.dataclass(frozen=True)
class CodeRequirement:
    """「コードのタグから何か所以上参照されていること」という条件です。

    たとえば「承認済みのソフトウェア要件は、コードの ``@satisfies`` で参照されていること」
    （＝実装されていること）を確かめるときに使います。

    Attributes:
        tag: 数えるタグの名前です（例：``"satisfies"``）。[code] の tags にある名前だけを使えます。
        min_count: 最低限必要な、タグの数（コードの場所の数）です（1 以上）。
    """

    tag: str
    min_count: int = 1


#: 1 つの条件は、リンクの条件・フィールドの条件・コードの条件のどれかです。
Requirement = LinkRequirement | FieldRequirement | CodeRequirement


@dataclasses.dataclass(frozen=True)
class AnyOf:
    """「並べた条件のうち、どれか 1 つを満たせばよい」という条件です。

    設定ファイルには ``{ any_of = [{ incoming = "verifies" }, { field = "rationale" }] }``
    のように書きます。たとえば観点マトリクスのセルは「検証ケースから参照されている」か
    「確かめない理由が書いてある」のどちらかで埋まっている、と言いたいときに使います。

    Attributes:
        options: 並べた条件です（書いた順）。
    """

    options: tuple[Requirement, ...]


#: 規則の require や、観点マトリクスの filled に書ける条件です。
#: 1 つの条件か、「どれか 1 つを満たせばよい」条件の並び（AnyOf）です。
Condition = Requirement | AnyOf


@dataclasses.dataclass(frozen=True)
class Rule:
    """網羅の規則 1 つ分です。

    Attributes:
        id: 規則の名前です。結果に出るほか、check_rules で 1 つだけ調べるときに使います。
        description: 規則の説明です。人が読んで意味が分かるように書きます。
        select: 規則を当てはめる need の選び方です。
        require: 選んだ need が満たすべき条件です。
    """

    id: str
    description: str
    select: Selector
    require: Condition


@dataclasses.dataclass(frozen=True)
class Breakdown:
    """件数の内訳を出す指定（[[watch.breakdowns]]）1 つ分です。

    Attributes:
        type: 内訳を出す need の型です（例：``"swverif"``）。
        field: 値ごとに数えるフィールドです（例：``"environment"``）。
    """

    type: str
    field: str


@dataclasses.dataclass(frozen=True)
class CodeConfig:
    """コードのタグを読むための設定（[code]）です。

    Attributes:
        root: paths の起点になるフォルダです（設定ファイルのあるフォルダ）。
            結果に出すファイルのパスも、このフォルダからの相対パスになります。
        paths: 読むフォルダやファイルです（root からの相対パス）。フォルダなら、その下を全部読みます。
        extensions: 読むファイルの拡張子です（小文字にそろえ、``.`` から始めます）。
            paths にファイルを直接書いたときは、拡張子にかかわらず読みます。
        tags: 読むタグの名前です（``@`` や ``\\`` は付けません）。
        id_pattern: ID の形を表す正規表現です。タグのあとの語が ID かどうかを見分けるのに使います。
    """

    root: Path
    paths: tuple[str, ...]
    extensions: tuple[str, ...] = DEFAULT_CODE_EXTENSIONS
    tags: tuple[str, ...] = DEFAULT_CODE_TAGS
    id_pattern: str = DEFAULT_ID_PATTERN


@dataclasses.dataclass(frozen=True)
class NeedAxis:
    """観点マトリクスの軸（行や列）を、need の集まりで作る指定です。

    例：行を「インタフェースの need」にして、セルから ``concerns`` というリンクで指す
    ``{ select = { type = "swif" }, link = "concerns" }``

    Attributes:
        select: 軸にする need の選び方です（規則の select と同じ書き方です）。
        link: セルから、軸の need を指すリンクの名前です。
    """

    select: Selector
    link: str


@dataclasses.dataclass(frozen=True)
class ValueAxis:
    """観点マトリクスの軸を、フィールドの値で作る指定です。

    例：列を「ガイドワード」にして、セルの ``guideword`` フィールドに値を書く
    ``{ field = "guideword" }``

    Attributes:
        field: セルのどのフィールドに、軸の値を書くかです。
        values: 軸の値の一覧です。空なら、ubproject.toml でそのフィールドに決めた
            取り得る値（enum）を使います。
    """

    field: str
    values: tuple[str, ...] = ()


#: 観点マトリクスの軸は、need の集まりか、フィールドの値のどちらかです。
Axis = NeedAxis | ValueAxis


@dataclasses.dataclass(frozen=True)
class Matrix:
    """観点マトリクス 1 つ分です。

    「行 × 列」のすべての組み合わせに、セル（need）が 1 つ以上あり、
    セルが filled の条件を満たしていることを確かめるための設定です。

    Attributes:
        id: マトリクスの名前です。結果に出るほか、check_matrices で 1 つだけ調べるときに使います。
        description: マトリクスの説明です。
        rows: 行の軸です。
        columns: 列の軸です。
        cells: セルにする need の選び方です。
        filled: セルが「埋まっている」とみなす条件です。``None`` なら、セルがあるだけで
            埋まっているとみなします（検証ケース自身をセルにするときなど）。
    """

    id: str
    description: str
    rows: Axis
    columns: Axis
    cells: Selector
    filled: Condition | None = None


@dataclasses.dataclass(frozen=True)
class McpConfig:
    """設定ファイル全体です。

    Attributes:
        path: 読み込んだ設定ファイルのパスです。
        rules: 網羅の規則の一覧です（ファイルに書いた順）。
        watch_fields: 値が入っていたら一覧に出すフィールドです。
        breakdowns: 件数の内訳を出す指定の一覧です。
        code: コードのタグを読むための設定です。[code] を書いていなければ ``None`` です。
        matrices: 観点マトリクスの一覧です（ファイルに書いた順）。
    """

    path: Path
    rules: tuple[Rule, ...] = ()
    watch_fields: tuple[str, ...] = ()
    breakdowns: tuple[Breakdown, ...] = ()
    code: CodeConfig | None = None
    matrices: tuple[Matrix, ...] = ()


class ConfigError(ValueError):
    """設定ファイルの書き方に誤りがあるときのエラーです。

    メッセージには「どこが」「どう違うか」を入れます。
    たとえば ``rules[2]（id = "x"）.require: incoming・outgoing・field のどれか 1 つだけを書いてください``
    のようにして、AI も人も、すぐに直せるようにします。
    """


# -----------------------------------------------------------------------------
# 読み込み
# -----------------------------------------------------------------------------

def load_config(path: Path) -> McpConfig:
    """設定ファイルを読み込み、書き方を確かめてから ``McpConfig`` にまとめます。

    Args:
        path: 設定ファイルのパスです。

    Returns:
        読み込んだ設定です。

    Raises:
        FileNotFoundError: ファイルがないとき。
        ConfigError: TOML として読めないとき、または書き方に誤りがあるとき。
    """
    if not path.is_file():
        raise FileNotFoundError(f"設定ファイルが見つかりません: {path}")
    try:
        data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} を TOML として読めませんでした: {exc}") from exc

    _check_keys(data, {"rules", "watch", "code", "matrices"}, "設定ファイル")

    raw_rules: Any = data.get("rules", [])
    if not isinstance(raw_rules, list):
        raise ConfigError("rules は [[rules]] の形（表の並び）で書いてください。")
    rules: tuple[Rule, ...] = tuple(
        _parse_rule(raw, index) for index, raw in enumerate(raw_rules, start=1)
    )
    _check_unique_ids("規則", [rule.id for rule in rules])

    watch_fields, breakdowns = _parse_watch(data.get("watch", {}))

    # paths は「設定ファイルのあるフォルダ」から数えます。設定ファイルはふつうリポジトリの
    # ルートに置くので、paths = ["src"] と書けば、リポジトリの src フォルダを指せます。
    code: CodeConfig | None = None
    if "code" in data:
        code = _parse_code(data["code"], path.parent)

    raw_matrices: Any = data.get("matrices", [])
    if not isinstance(raw_matrices, list):
        raise ConfigError("matrices は [[matrices]] の形（表の並び）で書いてください。")
    matrices: tuple[Matrix, ...] = tuple(
        _parse_matrix(raw, index) for index, raw in enumerate(raw_matrices, start=1)
    )
    _check_unique_ids("観点マトリクス", [matrix.id for matrix in matrices])

    _check_code_conditions(rules, matrices, code)

    return McpConfig(
        path=path,
        rules=rules,
        watch_fields=watch_fields,
        breakdowns=breakdowns,
        code=code,
        matrices=matrices,
    )


def _parse_rule(raw: Any, index: int) -> Rule:
    """[[rules]] の 1 つ分を読みます。

    エラーメッセージで場所が分かるように、何番目の規則か（1 から数えます）と、
    id が読めたあとは id も添えます。
    """
    where: str = f"rules[{index}]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: 規則は表（キーと値の組）で書いてください。")
    _check_keys(raw, {"id", "description", "select", "require"}, where)

    rule_id: Any = raw.get("id")
    if not isinstance(rule_id, str) or not rule_id.strip():
        raise ConfigError(f"{where}: id（規則の名前）を文字列で書いてください。")
    where = f'{where}（id = "{rule_id}"）'

    if "require" not in raw:
        raise ConfigError(f"{where}: require（満たすべき条件）がありません。")

    return Rule(
        id=rule_id,
        description=str(raw.get("description", "")),
        select=_parse_select(raw.get("select", {}), f"{where}.select"),
        require=_parse_condition(raw["require"], f"{where}.require"),
    )


def _parse_select(raw: Any, where: str) -> Selector:
    """select（規則を当てはめる need の選び方）を読みます。"""
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: 表（キーと値の組）で書いてください。")
    _check_keys(raw, {"type", "status", "exclude_status", "where"}, where)

    raw_where: Any = raw.get("where", {})
    if not isinstance(raw_where, dict):
        raise ConfigError(f'{where}.where: {{ フィールド名 = "値" }} の形で書いてください。')

    return Selector(
        types=_strings(raw.get("type", ()), f"{where}.type"),
        statuses=_strings(raw.get("status", ()), f"{where}.status"),
        exclude_statuses=_strings(raw.get("exclude_status", ()), f"{where}.exclude_status"),
        where={
            str(name): _strings(value, f"{where}.where.{name}") for name, value in raw_where.items()
        },
    )


def _parse_condition(raw: Any, where: str) -> Condition:
    """条件（規則の require や、観点マトリクスの filled）を読みます。

    条件は、1 つの条件の表か、``{ any_of = [表, 表, ...] }``（どれか 1 つを満たせばよい）です。

    表を並べただけの書き方（``require = [表, 表]``）は受け付けません。
    「全部」なのか「どれか 1 つ」なのか、読む人によって受け取り方が分かれてしまうからです。
    """
    if isinstance(raw, list):
        raise ConfigError(
            f"{where}: 条件を並べて「どれか 1 つを満たせばよい」とするときは、"
            "{ any_of = [{ ... }, { ... }] } の形で書いてください。"
        )
    if not (isinstance(raw, dict) and "any_of" in raw):
        return _parse_require(raw, where)

    _check_keys(raw, {"any_of"}, where)  # any_of と一緒に、ほかのキーは書けません
    options: Any = raw["any_of"]
    if not isinstance(options, list) or not options:
        raise ConfigError(f"{where}.any_of: 条件の表を 1 つ以上、[ ] の中に並べてください。")
    parsed: list[Requirement] = []
    for index, option in enumerate(options, start=1):
        if isinstance(option, dict) and "any_of" in option:
            # any_of の中に any_of を書いても意味は同じなので、分かりやすさのために受け付けません。
            raise ConfigError(f"{where}.any_of[{index}]: any_of の中に any_of は書けません。")
        parsed.append(_parse_require(option, f"{where}.any_of[{index}]"))
    return AnyOf(options=tuple(parsed))


def _parse_require(raw: Any, where: str) -> Requirement:
    """require（選んだ need が満たすべき条件）を読みます。

    条件は次の 4 つのうち、どれか 1 つだけを書きます。

    - ``incoming = "<リンク名>"``：そのリンクで、ほかの need から参照されていること
    - ``outgoing = "<リンク名>"``：そのリンクで、ほかの need を参照していること
    - ``field = "<フィールド名>"``：そのフィールドに値が入っていること（``empty = true`` なら空であること）
    - ``code = "<タグの名前>"``：コードのそのタグ（例：``@satisfies``）から参照されていること

    リンクの条件には ``min``（最低本数）と ``linked_type``（相手の型）を、
    コードの条件には ``min``（最低限必要なタグの数）を足せます。
    """
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: 表（キーと値の組）で書いてください。")
    _check_keys(raw, {"incoming", "outgoing", "field", "code", "min", "linked_type", "empty"}, where)

    kinds: list[str] = [kind for kind in ("incoming", "outgoing", "field", "code") if kind in raw]
    if len(kinds) != 1:
        raise ConfigError(f"{where}: incoming・outgoing・field・code のどれか 1 つだけを書いてください。")
    kind: str = kinds[0]

    # ほかの種類の条件のためのキーを書いても意味がないので、黙って無視せず、誤りとして知らせます。
    if "linked_type" in raw and kind not in ("incoming", "outgoing"):
        raise ConfigError(f"{where}: linked_type は incoming・outgoing と一緒に使います。")
    if "empty" in raw and kind != "field":
        raise ConfigError(f"{where}: empty は field と一緒に使います。")

    if kind == "field":
        if "min" in raw:
            raise ConfigError(f"{where}: min は incoming・outgoing・code と一緒に使います。")
        empty: Any = raw.get("empty", False)
        if not isinstance(empty, bool):
            raise ConfigError(f"{where}.empty: true か false で書いてください。")
        return FieldRequirement(field=_name(raw["field"], f"{where}.field"), empty=empty)

    min_count: Any = raw.get("min", 1)
    # True や False も Python では整数の仲間なので、type で bool を除いて確かめます。
    if type(min_count) is not int or min_count < 1:
        raise ConfigError(f"{where}.min: 1 以上の整数で書いてください。")

    if kind == "code":
        # タグの名前が [code] の tags にあるかは、[code] を読んだあと（_check_code_conditions）で確かめます。
        return CodeRequirement(tag=_tag_name(raw["code"], f"{where}.code"), min_count=min_count)

    direction: Literal["incoming", "outgoing"] = "incoming" if kind == "incoming" else "outgoing"
    return LinkRequirement(
        direction=direction,
        link=_name(raw[kind], f"{where}.{kind}"),
        min_count=min_count,
        linked_types=_strings(raw.get("linked_type", ()), f"{where}.linked_type"),
    )


def _parse_watch(raw: Any) -> tuple[tuple[str, ...], tuple[Breakdown, ...]]:
    """[watch]（注目するもの）を読みます。"""
    if not isinstance(raw, dict):
        raise ConfigError("watch は [watch] の表として書いてください。")
    _check_keys(raw, {"fields", "breakdowns"}, "watch")

    fields: tuple[str, ...] = _strings(raw.get("fields", ()), "watch.fields")

    raw_breakdowns: Any = raw.get("breakdowns", [])
    if not isinstance(raw_breakdowns, list):
        raise ConfigError("watch.breakdowns は [[watch.breakdowns]] の形で書いてください。")
    breakdowns: list[Breakdown] = []
    for index, item in enumerate(raw_breakdowns, start=1):
        where: str = f"watch.breakdowns[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{where}: 表（キーと値の組）で書いてください。")
        _check_keys(item, {"type", "field"}, where)
        if "type" not in item or "field" not in item:
            raise ConfigError(f"{where}: type と field の両方を書いてください。")
        breakdowns.append(Breakdown(
            type=_name(item["type"], f"{where}.type"),
            field=_name(item["field"], f"{where}.field"),
        ))
    return fields, tuple(breakdowns)


def _parse_matrix(raw: Any, index: int) -> Matrix:
    """[[matrices]] の 1 つ分を読みます。

    書き方の例（インタフェース × ガイドワード）::

        [[matrices]]
        id = "interface-x-guideword"
        description = "インタフェース × ガイドワード（SWE.5 の観点）"
        rows = { select = { type = "swif" }, link = "concerns" }
        columns = { field = "guideword" }
        cells = { type = "swvp" }
        filled = { any_of = [{ incoming = "verifies" }, { field = "rationale" }] }
    """
    where: str = f"matrices[{index}]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: 観点マトリクスは表（キーと値の組）で書いてください。")
    _check_keys(raw, {"id", "description", "rows", "columns", "cells", "filled"}, where)

    matrix_id: Any = raw.get("id")
    if not isinstance(matrix_id, str) or not matrix_id.strip():
        raise ConfigError(f"{where}: id（観点マトリクスの名前）を文字列で書いてください。")
    where = f'{where}（id = "{matrix_id}"）'

    for key, meaning in (("rows", "行"), ("columns", "列"), ("cells", "セルにする need の選び方")):
        if key not in raw:
            raise ConfigError(f"{where}: {key}（{meaning}）がありません。")

    return Matrix(
        id=matrix_id,
        description=str(raw.get("description", "")),
        rows=_parse_axis(raw["rows"], f"{where}.rows"),
        columns=_parse_axis(raw["columns"], f"{where}.columns"),
        cells=_parse_select(raw["cells"], f"{where}.cells"),
        filled=_parse_condition(raw["filled"], f"{where}.filled") if "filled" in raw else None,
    )


def _parse_axis(raw: Any, where: str) -> Axis:
    """観点マトリクスの軸（rows や columns）を読みます。

    軸は、次の 2 つの書き方のどちらかです。

    - ``{ select = { ... }, link = "<リンク名>" }``：選んだ need を軸にし、セルからリンクで指す
    - ``{ field = "<フィールド名>" }``：セルのフィールドの値を軸にする
      （値の一覧は ``values = [...]`` に書くか、省略して ubproject.toml の enum を使う）
    """
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: 表（キーと値の組）で書いてください。")
    _check_keys(raw, {"select", "link", "field", "values"}, where)

    if ("link" in raw) == ("field" in raw):
        raise ConfigError(
            f"{where}: link（need を軸にする）か field（値を軸にする）のどちらか 1 つだけを書いてください。"
        )
    if "link" in raw:
        if "values" in raw:
            raise ConfigError(f"{where}: values は field と一緒に使います。")
        if "select" not in raw:
            raise ConfigError(f"{where}: link と一緒に、select（軸にする need の選び方）も書いてください。")
        return NeedAxis(
            select=_parse_select(raw["select"], f"{where}.select"),
            link=_name(raw["link"], f"{where}.link"),
        )

    if "select" in raw:
        raise ConfigError(f"{where}: select は link と一緒に使います。")
    values: tuple[str, ...] = ()
    if "values" in raw:
        values = tuple(dict.fromkeys(_strings(raw["values"], f"{where}.values")))
        if not values or any(not value.strip() for value in values):
            raise ConfigError(
                f"{where}.values: 空でない値を 1 つ以上書いてください"
                "（省略すると ubproject.toml の enum を使います）。"
            )
    return ValueAxis(field=_name(raw["field"], f"{where}.field"), values=values)


def _parse_code(raw: Any, root: Path) -> CodeConfig:
    """[code]（コードのタグを読むための設定）を読みます。

    書き方の例::

        [code]
        paths = ["src", "test/unit"]       # 読むフォルダやファイル（必ず書きます）
        extensions = [".c", ".h"]          # 読む拡張子（省略すると .c と .h）
        tags = ["satisfies"]               # 読むタグの名前（省略すると satisfies）
        id_pattern = "[A-Z][A-Z0-9_]*_[0-9]+"   # ID の形（省略すると、この形）

    Args:
        raw: [code] の表です。
        root: paths の起点にするフォルダ（設定ファイルのあるフォルダ）です。
    """
    if not isinstance(raw, dict):
        raise ConfigError("code は [code] の表として書いてください。")
    _check_keys(raw, {"paths", "extensions", "tags", "id_pattern"}, "code")

    if "paths" not in raw:
        raise ConfigError('code: paths（読むフォルダやファイル）を書いてください。例：paths = ["src"]')
    paths: tuple[str, ...] = _strings(raw["paths"], "code.paths")
    if not paths or any(not item.strip() for item in paths):
        raise ConfigError('code.paths: 空でないパスを 1 つ以上書いてください。例：paths = ["src"]')

    # dict.fromkeys は「重なりを除き、書いた順は保つ」ために使っています
    # （".c" と "c" のように、そろえると同じになるものを 2 回数えないためです）。
    extensions: tuple[str, ...] = tuple(dict.fromkeys(
        _extension(item, "code.extensions")
        for item in _strings(raw.get("extensions", DEFAULT_CODE_EXTENSIONS), "code.extensions")
    ))
    tags: tuple[str, ...] = tuple(dict.fromkeys(
        _tag_name(item, "code.tags")
        for item in _strings(raw.get("tags", DEFAULT_CODE_TAGS), "code.tags")
    ))
    if not extensions:
        raise ConfigError('code.extensions: 拡張子を 1 つ以上書いてください。例：extensions = [".c", ".h"]')
    if not tags:
        raise ConfigError('code.tags: タグの名前を 1 つ以上書いてください。例：tags = ["satisfies"]')

    return CodeConfig(
        root=root,
        paths=paths,
        extensions=extensions,
        tags=tags,
        id_pattern=_id_pattern(raw.get("id_pattern", DEFAULT_ID_PATTERN)),
    )


def code_requirements(condition: Condition | None) -> list[CodeRequirement]:
    """条件の中にある、コードの条件をすべて取り出します（any_of の中も見ます）。

    コードを読む必要があるか（``bool(code_requirements(...))``）を決めるのにも使います。
    """
    if condition is None:
        return []
    options: tuple[Requirement, ...] = (
        condition.options if isinstance(condition, AnyOf) else (condition,)
    )
    return [option for option in options if isinstance(option, CodeRequirement)]


def _check_code_conditions(
    rules: Iterable[Rule],
    matrices: Iterable[Matrix],
    code: CodeConfig | None,
) -> None:
    """コードの条件（code = "satisfies" など）が、[code] と食い違っていないかを確かめます。

    [code] がないと、どのファイルを読めばよいか分からず、条件を調べられません。
    また、tags にないタグの名前を書くと「どのコードからも参照されていない」という
    間違った結果になってしまうので、ここで先に知らせます。
    """
    places: list[tuple[str, Condition | None]] = [
        (f'rules[{index}]（id = "{rule.id}"）.require', rule.require)
        for index, rule in enumerate(rules, start=1)
    ]
    places += [
        (f'matrices[{index}]（id = "{matrix.id}"）.filled', matrix.filled)
        for index, matrix in enumerate(matrices, start=1)
    ]
    for place, condition in places:
        for requirement in code_requirements(condition):
            where: str = f"{place}.code"
            if code is None:
                raise ConfigError(
                    f"{where}: コードの条件を使うには、読むフォルダなどを書いた [code] も必要です。"
                )
            if requirement.tag not in code.tags:
                raise ConfigError(
                    f"{where}: タグ「{requirement.tag}」は [code] の tags にありません。"
                    f"使えるもの: {', '.join(code.tags)}。"
                )


# -----------------------------------------------------------------------------
# 書き方を確かめる小さな関数
# -----------------------------------------------------------------------------

def _check_keys(table: Mapping[str, Any], allowed: Iterable[str], where: str) -> None:
    """表に、知らないキーが入っていないかを確かめます。

    キーの書き間違い（例：``staus``）は、黙って無視すると「条件が効いていない」ことに
    気づけません。そこで、知らないキーはエラーにして、近い綴りの候補を添えます。
    """
    known: list[str] = sorted(allowed)
    for key in table:
        if key not in known:
            close: list[str] = difflib.get_close_matches(key, known, n=1, cutoff=0.5)
            hint: str = f"「{close[0]}」の書き間違いではありませんか？" if close else ""
            raise ConfigError(
                f"{where}: 「{key}」というキーは使えません。使えるキー: {', '.join(known)}。{hint}"
            )


def _strings(value: Any, where: str) -> tuple[str, ...]:
    """文字列 1 つ、または文字列のリストを受け取り、タプルにそろえます。

    ``status = "approved"`` とも ``status = ["draft", "approved"]`` とも書けるようにするためです。
    """
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value):
        return tuple(value)
    raise ConfigError(f'{where}: 文字列か、文字列のリスト（例：["a", "b"]）で書いてください。')


def _name(value: Any, where: str) -> str:
    """空でない文字列 1 つ（リンク名やフィールド名）を受け取ります。"""
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: 名前を文字列で書いてください。")
    return value


def _tag_name(value: Any, where: str) -> str:
    """タグの名前を受け取り、先頭の ``@`` や ``\\`` を外してそろえます。

    コメントには ``@satisfies`` と書くので、設定にも ``"@satisfies"`` と書きたくなります。
    どちらで書いても同じ意味になるように、ここで ``satisfies`` にそろえます。
    """
    name: str = _name(value, where).strip().lstrip("@\\")
    if not _TAG_NAME_RE.fullmatch(name):
        raise ConfigError(
            f"{where}: タグの名前「{value}」には、英字・数字・_ だけを使ってください（例：satisfies）。"
        )
    return name


def _extension(value: str, where: str) -> str:
    """拡張子を ``.c`` のような形（小文字で、``.`` から始まる形）にそろえます。

    ``"c"`` と書いても ``".C"`` と書いても、同じ ``.c`` として扱います。
    """
    text: str = value.strip().lower()
    if not text.startswith("."):
        text = "." + text
    if len(text) < 2 or "/" in text or "\\" in text:
        raise ConfigError(f'{where}: 拡張子「{value}」の書き方を確かめてください（例：".c"）。')
    return text


def _id_pattern(value: Any) -> str:
    """ID の形（正規表現）を受け取り、使える形かを確かめます。

    正規表現とは、文字の並びの形を表す書き方です（例：``[0-9]+`` は「数字が 1 文字以上」）。
    Python の式とは違い、文字の形を表すだけなので、設定ファイルに書いても何かが実行される
    （eval される）ことはありません。
    """
    if not isinstance(value, str) or not value:
        raise ConfigError("code.id_pattern: ID の形を、正規表現の文字列で書いてください。")
    try:
        pattern: re.Pattern[str] = re.compile(value)
    except re.error as exc:
        raise ConfigError(f"code.id_pattern: 正規表現として読めませんでした（{exc}）。") from exc
    if pattern.fullmatch(""):
        # 空の文字に当てはまると、どんな語も「ID の形」になってしまいます。
        raise ConfigError(
            "code.id_pattern: 空の文字にも当てはまってしまいます。ID の形にだけ当てはまるようにしてください"
            "（例：[A-Z][A-Z0-9_]*_[0-9]+）。"
        )
    return value


def _check_unique_ids(kind: str, ids: Iterable[str]) -> None:
    """id が重なっていないかを確かめます（1 つだけ調べるときに区別できなくなるため）。

    Args:
        kind: 何の id か（「規則」や「観点マトリクス」）です。エラーメッセージに使います。
        ids: 書いた順の id です。
    """
    seen: set[str] = set()
    for item_id in ids:
        if item_id in seen:
            raise ConfigError(
                f"{kind}の id「{item_id}」が 2 回使われています。id は重ならないようにしてください。"
            )
        seen.add(item_id)
