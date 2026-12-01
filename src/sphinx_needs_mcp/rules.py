"""網羅の規則を調べるモジュールです。

設定ファイル（sphinx-needs-mcp.toml）に書いた規則を 1 つずつ need に当てはめ、
守れていない need と、その理由を返します。

規則の調べ方
------------
規則 1 つは「選び方（select）」と「条件（require）」の組です。

1. select に合う need を選びます（例：型が swreq で、ステータスが approved のもの）
2. 選んだ need が 1 件ずつ require を満たすかを見ます（例：verifies で参照されているか、
   コードの ``@satisfies`` から参照されているか）。``any_of`` で並べた条件なら、
   どれか 1 つを満たしていればよしとします
3. 満たしていない need を、理由を添えて違反として返します

選び方（``is_selected``）と条件の判定（``condition_failure``）は、観点マトリクス
（matrices.py）でも同じものを使います。書き方が同じなら、意味も同じになるようにするためです。

ビルド（needs_warnings）との違い
--------------------------------
合否を決めるのは、これまでどおり Sphinx のビルドです。この規則は、
「どの need が、なぜ守れていないか」を AI が細かく調べるためのものです。
ビルドより前の段階（draft のうち）に、手当てが必要なものを先に見つける使い方もできます。

このモジュールも MCP には依存していないので、テストや CI のスクリプトから直接呼べます。
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from sphinx_needs_mcp import query
from sphinx_needs_mcp.code import CodeIndex, scan_code
from sphinx_needs_mcp.config import (
    AnyOf,
    CodeRequirement,
    Condition,
    ConfigError,
    FieldRequirement,
    LinkRequirement,
    McpConfig,
    Requirement,
    Rule,
    Selector,
    code_requirements,
)
from sphinx_needs_mcp.schema import require_name
from sphinx_needs_mcp.store import NeedsStore

#: 規則ごとに返す違反の件数の、既定値と最大値です。
DEFAULT_VIOLATION_LIMIT: int = 50
MAX_VIOLATION_LIMIT: int = 500

#: 理由の文に入れるフィールドの値の長さの上限です（長い本文で結果がふくらまないように）。
VALUE_PREVIEW: int = 80


# -----------------------------------------------------------------------------
# 規則を調べる
# -----------------------------------------------------------------------------

def check_rules(
    store: NeedsStore,
    config: McpConfig,
    rule_id: str | None = None,
    limit: int = DEFAULT_VIOLATION_LIMIT,
    code: CodeIndex | None = None,
) -> dict[str, Any]:
    """設定ファイルの規則を調べ、規則ごとの結果を返します。

    Args:
        store: 読み込んだ needs.json です。
        config: 読み込んだ設定ファイルです。
        rule_id: 指定すると、その規則だけを調べます。
        limit: 規則ごとに返す違反の件数の上限です（1〜500）。件数そのものは別に返します。
        code: コードのタグの索引です。省略すると、コードの条件を使う規則があるときだけ、
            [code] の設定に従ってここでコードを読みます。

    Returns:
        ``config``（設定ファイルのパス）、``summary``（全体の件数）、
        ``rules``（規則ごとの結果）を含む辞書です。規則ごとの結果には、
        ``checked``（調べた need の数）、``passed``（守れているか）、
        ``violation_count``（違反の数）、``violations``（違反した need と理由）が入ります。

    Raises:
        UnknownNameError: rule_id が設定にないとき、または規則に書いた型・リンク・
            フィールドの名前がプロジェクトにないとき。
        ConfigError: コードの条件を使う規則があるのに、[code] の設定がないとき。
    """
    rules: list[Rule] = list(config.rules)
    if rule_id is not None:
        name: str = require_name("規則", rule_id, [rule.id for rule in rules], place="設定ファイル")
        rules = [rule for rule in rules if rule.id == name]

    # コードを読むのは、コードの条件を使う規則を調べるときだけにします（読む手間を省くため）。
    if code is None and any(code_requirements(rule.require) for rule in rules):
        if config.code is None:
            raise ConfigError("コードの条件を使う規則がありますが、設定ファイルに [code] がありません。")
        code = scan_code(config.code)

    capped: int = max(1, min(MAX_VIOLATION_LIMIT, limit))
    results: list[dict[str, Any]] = [_evaluate(store, rule, capped, code) for rule in rules]
    failed: int = sum(1 for result in results if not result["passed"])

    return {
        "config": config.path.as_posix(),
        "summary": {
            "rules": len(results),
            "passed": len(results) - failed,
            "failed": failed,
            "violations": sum(result["violation_count"] for result in results),
        },
        "rules": results,
    }


def _evaluate(store: NeedsStore, rule: Rule, limit: int, code: CodeIndex | None) -> dict[str, Any]:
    """規則 1 つを調べます。"""
    # 名前の誤りを先に見つけます。誤ったままだと「対象 0 件で合格」のように、
    # 間違いに気づけない結果になってしまうからです。
    prefix: str = f"規則「{rule.id}」の"
    check_selector_names(store, rule.select, prefix)
    check_condition_names(store, rule.require, prefix)

    selected: list[dict[str, Any]] = [
        store.needs[need_id]
        for need_id in sorted(store.needs)
        if is_selected(store.needs[need_id], rule.select)
    ]
    violations: list[dict[str, Any]] = []
    for need in selected:
        reason: str | None = condition_failure(store, need, rule.require, code)
        if reason is not None:
            violations.append({**query.summarize(need), "reason": reason})

    result: dict[str, Any] = {
        "id": rule.id,
        "description": rule.description,
        "checked": len(selected),
        "passed": not violations,
        "violation_count": len(violations),
        "violations": violations[:limit],
    }
    if len(violations) > limit:
        result["truncated"] = True
    if not selected:
        # 0 件は「守れている」のではなく、選び方が間違っている可能性が高いので、知らせます。
        result["note"] = "対象の need が 0 件でした。select の条件が意図どおりか確かめてください。"
    return result


def check_selector_names(store: NeedsStore, select: Selector, prefix: str) -> None:
    """選び方に書いた型・ステータス・フィールドの名前が、プロジェクトにあるかを確かめます。

    名前の誤りを先に見つけるのは、誤ったままだと「対象 0 件で合格」のように、
    間違いに気づけない結果になってしまうからです。

    Args:
        store: 読み込んだ needs.json です。
        select: 確かめる選び方です。
        prefix: エラーメッセージの頭に付ける言葉です（例：「規則「a」の」）。

    Raises:
        UnknownNameError: プロジェクトにない名前があったとき。近い名前を添えます。
    """
    schema = store.schema
    for type_name in select.types:
        require_name(f"{prefix} need の型", type_name, schema.types)

    # ステータスは、取り得る値の一覧（ubproject.toml の enum）が分かるときだけ確かめます。
    status_field = schema.fields.get("status")
    if status_field is not None and status_field.enum is not None:
        for status in (*select.statuses, *select.exclude_statuses):
            require_name(f"{prefix}ステータス", status, status_field.enum)

    for field_name in select.where:
        require_name(f"{prefix}フィールド", field_name, [*schema.fields, "tags"])


def check_condition_names(store: NeedsStore, condition: Condition, prefix: str) -> None:
    """条件に書いたリンク・型・フィールドの名前が、プロジェクトにあるかを確かめます。

    Args:
        store: 読み込んだ needs.json です。
        condition: 確かめる条件です（any_of なら、並べた条件をすべて確かめます）。
        prefix: エラーメッセージの頭に付ける言葉です。

    Raises:
        UnknownNameError: プロジェクトにない名前があったとき。近い名前を添えます。
    """
    schema = store.schema
    options: tuple[Requirement, ...] = condition.options if isinstance(condition, AnyOf) else (condition,)
    for requirement in options:
        if isinstance(requirement, LinkRequirement):
            require_name(f"{prefix}リンク", requirement.link, schema.links)
            for type_name in requirement.linked_types:
                require_name(f"{prefix} need の型", type_name, schema.types)
        elif isinstance(requirement, FieldRequirement):
            require_name(f"{prefix}フィールド", requirement.field, [*schema.fields, "tags"])
        # コードの条件のタグの名前は、設定ファイルを読むときに [code] の tags と照らし合わせ済みです。


def is_selected(need: dict[str, Any], select: Selector) -> bool:
    """need が select の条件に合うかを判定します（条件はすべて「かつ」）。"""
    if select.types and need.get("type") not in select.types:
        return False
    status: Any = need.get("status")
    if select.statuses and status not in select.statuses:
        return False
    if status in select.exclude_statuses:
        return False
    for field_name, candidates in select.where.items():
        # 候補のどれか 1 つに当てはまればよい、という意味で any を使います。
        # 一致の判定（tags のようなリストは「含むか」）は search_needs と同じものを使います。
        if not any(query.matches_value(need.get(field_name), c) for c in candidates):
            return False
    return True


def condition_failure(
    store: NeedsStore,
    need: dict[str, Any],
    condition: Condition,
    code: CodeIndex | None,
) -> str | None:
    """need が条件を満たしていなければ、その理由を返します。満たしていれば ``None`` です。

    Args:
        store: 読み込んだ needs.json です。
        need: 調べる need です。
        condition: 条件です。any_of なら、並べた条件のどれか 1 つを満たしていればよしとします。
        code: コードのタグの索引です（コードの条件があるときだけ使います）。

    Returns:
        満たしていない理由です。any_of で、どれも満たしていなければ、
        「どれも満たしていません: 理由。理由」のように、すべての理由を並べます。
    """
    if not isinstance(condition, AnyOf):
        return _requirement_failure(store, need, condition, code)
    reasons: list[str] = []
    for option in condition.options:
        reason: str | None = _requirement_failure(store, need, option, code)
        if reason is None:
            return None  # どれか 1 つを満たしていれば十分です
        reasons.append(reason)
    return "どれも満たしていません: " + "。".join(reasons)


def _requirement_failure(
    store: NeedsStore,
    need: dict[str, Any],
    requirement: Requirement,
    code: CodeIndex | None,
) -> str | None:
    """1 つの条件を満たしていなければ、その理由を返します。満たしていれば ``None`` です。"""
    if isinstance(requirement, FieldRequirement):
        return _field_violation(need, requirement)
    if isinstance(requirement, CodeRequirement):
        if code is None:  # 呼ぶ側が先に読んでいるので、ふつうはここには来ません
            raise ConfigError("コードの条件を調べるには、コードのタグの索引が必要です。")
        return _code_violation(need, requirement, code)
    return _link_violation(store, need, requirement)


def _link_violation(store: NeedsStore, need: dict[str, Any], requirement: LinkRequirement) -> str | None:
    """リンクの本数が足りているかを確かめます。

    数えるのは、相手の need が実際に存在するリンクだけです。
    リンク先が存在しない（dead link）ものは、つながっているとは言えないからです。
    """
    link = store.schema.links[requirement.link]
    if requirement.direction == "incoming":
        # 逆リンク（verifies_back など）に、この need を参照している相手の ID が入っています。
        partners: list[str] = [str(i) for i in need.get(link.back_field) or [] if str(i) in store.needs]
    else:
        # need の一部分（"ID.part"）を指すリンクもあるので、"." より前で need 本体を探します。
        partners = [
            base for base in (str(i).split(".", 1)[0] for i in need.get(link.name) or [])
            if base in store.needs
        ]
    if requirement.linked_types:
        partners = [p for p in partners if store.needs[p].get("type") in requirement.linked_types]

    count: int = len(partners)
    if count >= requirement.min_count:
        return None

    partner_types: str = "・".join(requirement.linked_types)
    if requirement.direction == "incoming":
        what = f"{partner_types} からの {link.name}" if partner_types else link.name
        state = "で参照されていません" if count == 0 else f"で参照されているのが {count} 件だけです"
    else:
        what = f"{partner_types} への {link.name}" if partner_types else link.name
        state = "のリンクがありません" if count == 0 else f"のリンクが {count} 件だけです"
    # 例：「swverif からの verifies で参照されていません（1 件以上必要です）」
    return f"{what} {state}（{requirement.min_count} 件以上必要です）"


def _code_violation(need: dict[str, Any], requirement: CodeRequirement, code: CodeIndex) -> str | None:
    """コードのタグから、決めた数以上参照されているかを確かめます。

    数えるのは「タグの数（コードの場所の数）」です。同じ ID を、関数の宣言（.h）と
    定義（.c）の両方に書いていれば 2 と数えます。
    """
    count: int = len(code.locations(str(need["id"])).get(requirement.tag, []))
    if count >= requirement.min_count:
        return None
    state = "参照されていません" if count == 0 else f"参照されているのが {count} か所だけです"
    # 例：「コードの @satisfies で参照されていません（1 か所以上必要です）」
    return f"コードの @{requirement.tag} で{state}（{requirement.min_count} か所以上必要です）"


def _field_violation(need: dict[str, Any], requirement: FieldRequirement) -> str | None:
    """フィールドに値が入っているか（または空か）を確かめます。"""
    value: Any = need.get(requirement.field)
    has_value: bool = not query.is_empty(value)
    if requirement.empty and has_value:
        return f"{requirement.field} に値が残っています: {_preview(value)}"
    if not requirement.empty and not has_value:
        return f"{requirement.field} に値が入っていません"
    return None


# -----------------------------------------------------------------------------
# 注目するもの（status_report に足す内容）
# -----------------------------------------------------------------------------

def watch_report(store: NeedsStore, config: McpConfig) -> dict[str, Any]:
    """設定ファイルの [watch] に書いた内容をまとめます。

    Args:
        store: 読み込んだ needs.json です。
        config: 読み込んだ設定ファイルです。

    Returns:
        ``watched``（フィールド名 → 値が入っている need の一覧）と、
        ``breakdowns``（型とフィールドごとの、値の内訳）です。指定がなければ空の辞書です。

    Raises:
        UnknownNameError: 書いた型やフィールドの名前がプロジェクトにないとき。
    """
    fields: list[str] = [*store.schema.fields, "tags"]
    needs: list[dict[str, Any]] = [store.needs[k] for k in sorted(store.needs)]

    watched: dict[str, list[dict[str, Any]]] = {}
    for field_name in config.watch_fields:
        require_name("注目するフィールド（watch.fields）", field_name, fields)
        watched[field_name] = [
            {**query.summarize(need), "value": need[field_name]}
            for need in needs
            if not query.is_empty(need.get(field_name))
        ]

    breakdowns: list[dict[str, Any]] = []
    for breakdown in config.breakdowns:
        require_name("内訳の need の型（watch.breakdowns）", breakdown.type, store.schema.types)
        require_name("内訳のフィールド（watch.breakdowns）", breakdown.field, fields)
        # 値が入っていない need は "unset" として数えます（数え漏れに気づけるように）。
        counts: Counter[str] = Counter(
            str(need.get(breakdown.field) or "unset")
            for need in needs
            if need.get("type") == breakdown.type
        )
        breakdowns.append({
            "type": breakdown.type,
            "field": breakdown.field,
            "counts": dict(sorted(counts.items())),
        })

    report: dict[str, Any] = {}
    if config.watch_fields:
        report["watched"] = watched
    if breakdowns:
        report["breakdowns"] = breakdowns
    return report


def rule_list(config: McpConfig) -> list[dict[str, str]]:
    """設定にある規則の id と説明の一覧を返します（describe_project で案内するため）。"""
    return [{"id": rule.id, "description": rule.description} for rule in config.rules]


# -----------------------------------------------------------------------------
# 内部で使う小さな関数
# -----------------------------------------------------------------------------

def _preview(value: Any) -> str:
    """理由の文に入れるため、値を短くします。"""
    text: str = ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
    return text if len(text) <= VALUE_PREVIEW else text[: VALUE_PREVIEW - 1] + "…"
