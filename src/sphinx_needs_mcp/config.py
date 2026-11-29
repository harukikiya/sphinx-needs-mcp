"""設定ファイル（sphinx-needs-mcp.toml）を読み込むモジュールです。

設定ファイルには、2 種類のことを書きます。

1. **網羅の規則（[[rules]]）**
   「承認済みのソフトウェア要件は、検証ケースから参照されていること」のような決まりです。
   check_rules ツールが、この決まりを守っていない need と、その理由を返します。
2. **注目するもの（[watch]）**
   値が入っていたら知らせてほしいフィールド（TBD など）や、件数の内訳を出したいフィールドです。
   status_report ツールの結果に足されます。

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
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal

#: 設定ファイルの既定の名前です。サーバーを起動したフォルダにこの名前のファイルがあれば読みます。
DEFAULT_CONFIG: Path = Path("sphinx-needs-mcp.toml")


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


#: 条件はリンクの条件か、フィールドの条件のどちらかです。
Requirement = LinkRequirement | FieldRequirement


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
    require: Requirement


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
class McpConfig:
    """設定ファイル全体です。

    Attributes:
        path: 読み込んだ設定ファイルのパスです。
        rules: 網羅の規則の一覧です（ファイルに書いた順）。
        watch_fields: 値が入っていたら一覧に出すフィールドです。
        breakdowns: 件数の内訳を出す指定の一覧です。
    """

    path: Path
    rules: tuple[Rule, ...] = ()
    watch_fields: tuple[str, ...] = ()
    breakdowns: tuple[Breakdown, ...] = ()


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

    _check_keys(data, {"rules", "watch"}, "設定ファイル")

    raw_rules: Any = data.get("rules", [])
    if not isinstance(raw_rules, list):
        raise ConfigError("rules は [[rules]] の形（表の並び）で書いてください。")
    rules: tuple[Rule, ...] = tuple(
        _parse_rule(raw, index) for index, raw in enumerate(raw_rules, start=1)
    )
    _check_unique_ids(rules)

    watch_fields, breakdowns = _parse_watch(data.get("watch", {}))
    return McpConfig(path=path, rules=rules, watch_fields=watch_fields, breakdowns=breakdowns)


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
        require=_parse_require(raw["require"], f"{where}.require"),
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


def _parse_require(raw: Any, where: str) -> Requirement:
    """require（選んだ need が満たすべき条件）を読みます。

    条件は次の 3 つのうち、どれか 1 つだけを書きます。

    - ``incoming = "<リンク名>"``：そのリンクで、ほかの need から参照されていること
    - ``outgoing = "<リンク名>"``：そのリンクで、ほかの need を参照していること
    - ``field = "<フィールド名>"``：そのフィールドに値が入っていること（``empty = true`` なら空であること）

    リンクの条件には ``min``（最低本数）と ``linked_type``（相手の型）を足せます。
    """
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: 表（キーと値の組）で書いてください。")
    _check_keys(raw, {"incoming", "outgoing", "field", "min", "linked_type", "empty"}, where)

    kinds: list[str] = [kind for kind in ("incoming", "outgoing", "field") if kind in raw]
    if len(kinds) != 1:
        raise ConfigError(f"{where}: incoming・outgoing・field のどれか 1 つだけを書いてください。")
    kind: str = kinds[0]

    if kind == "field":
        # フィールドの条件に、リンク用の min や linked_type を書いても意味がないので、誤りとして知らせます。
        if "min" in raw or "linked_type" in raw:
            raise ConfigError(f"{where}: min と linked_type は incoming・outgoing と一緒に使います。")
        empty: Any = raw.get("empty", False)
        if not isinstance(empty, bool):
            raise ConfigError(f"{where}.empty: true か false で書いてください。")
        return FieldRequirement(field=_name(raw["field"], f"{where}.field"), empty=empty)

    if "empty" in raw:
        raise ConfigError(f"{where}: empty は field と一緒に使います。")
    min_count: Any = raw.get("min", 1)
    # True や False も Python では整数の仲間なので、type で bool を除いて確かめます。
    if type(min_count) is not int or min_count < 1:
        raise ConfigError(f"{where}.min: 1 以上の整数で書いてください。")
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


def _check_unique_ids(rules: Iterable[Rule]) -> None:
    """規則の id が重なっていないかを確かめます（1 つだけ調べるときに区別できなくなるため）。"""
    seen: set[str] = set()
    for rule in rules:
        if rule.id in seen:
            raise ConfigError(
                f"規則の id「{rule.id}」が 2 回使われています。id は重ならないようにしてください。"
            )
        seen.add(rule.id)
