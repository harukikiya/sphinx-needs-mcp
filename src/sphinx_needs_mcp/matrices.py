"""観点マトリクス（設定ファイルの [[matrices]]）を調べ、空欄を見つけるモジュールです。

観点マトリクスとは
------------------
「行 × 列」のすべての組み合わせについて、検証を考えたかどうかを確かめるための表です。
SWE.5（ソフトウェア結合テスト）の検証設計では、たとえば次のように使います。

- インタフェース × ガイドワード（なし・過大・過小・早すぎ・遅すぎ……）
- 状態 × イベント

表の 1 マスを「セル」と呼びます。セルを need にしておくと、「このマスは検証ケースで確かめる」
「このマスは起こり得ないので確かめない（理由つき）」を、ほかの need と同じようにトレースできます。
検証ケース自身をセルにして、「要件 × 検証環境」のような表を作ることもできます。

このモジュールが見つけるもの
----------------------------
1. **穴（holes）**：セルの need が 1 つもない組み合わせです。考え忘れの可能性があります
2. **埋まっていないセル（unfilled）**：セルの need はあるのに、filled の条件
   （検証ケースから参照されている、確かめない理由が書いてある、など）を満たしていないものです
3. **置き場所のないセル（misplaced）**：セルとして選んだのに、どの組み合わせにも当てはまらない
   need です（行へのリンクがない、列の値の書き間違い、など）

ビルド（needs_warnings）は need を 1 件ずつしか見られないので、2 は見つけられても、
1 の「need がない組み合わせ」は見つけられません。このモジュールは表全体を組み立てるので、
1 も見つけられます。

合否を決めるのは、これまでどおりビルドです。このモジュールは「どこが空いているか」を
AI が調べて埋めるためのものです。MCP には依存していないので、テストや CI のスクリプトから
直接呼ぶこともできます。
"""
from __future__ import annotations

from typing import Any

from sphinx_needs_mcp import query, rules
from sphinx_needs_mcp.code import CodeIndex, scan_code
from sphinx_needs_mcp.config import (
    Axis,
    ConfigError,
    Matrix,
    McpConfig,
    NeedAxis,
    code_requirements,
)
from sphinx_needs_mcp.schema import require_name
from sphinx_needs_mcp.store import NeedsStore

#: マトリクスごとに返す一覧（穴・埋まっていないセル・置き場所のないセル）の件数の、既定値と最大値です。
DEFAULT_MATRIX_LIMIT: int = 50
MAX_MATRIX_LIMIT: int = 500


# -----------------------------------------------------------------------------
# マトリクスを調べる
# -----------------------------------------------------------------------------

def check_matrices(
    store: NeedsStore,
    config: McpConfig,
    matrix_id: str | None = None,
    limit: int = DEFAULT_MATRIX_LIMIT,
    grid: bool = False,
    code: CodeIndex | None = None,
) -> dict[str, Any]:
    """設定ファイルの観点マトリクスを調べ、マトリクスごとの結果を返します。

    Args:
        store: 読み込んだ needs.json です。
        config: 読み込んだ設定ファイルです。
        matrix_id: 指定すると、そのマトリクスだけを調べます。
        limit: マトリクスごとに返す一覧の件数の上限です（1〜500）。件数そのものは別に返します。
        grid: ``True`` なら、マス目ごとのセルの一覧（grid）も返します。表にして人に見せるときに使います。
        code: コードのタグの索引です。省略すると、filled にコードの条件があるときだけ、
            [code] の設定に従ってここでコードを読みます。

    Returns:
        ``config``（設定ファイルのパス）、``summary``（全体の数）、``matrices``（マトリクスごとの結果）を
        含む辞書です。マトリクスごとの結果には、次が入ります。

        - ``rows``・``columns``：行と列（need の ID か、フィールドの値）
        - ``combinations``・``filled``：組み合わせの数と、そのうち埋まっている数
        - ``complete``：穴も、埋まっていないセルも、置き場所のないセルもないかどうか
        - ``hole_count``・``holes``：穴の数と、穴の一覧（行 → 列の一覧）
        - ``unfilled_count``・``unfilled``：埋まっていないセルの数と、一覧（要約・行・列・理由）
        - ``misplaced_count``・``misplaced``：置き場所のないセルの数と、一覧（要約・理由）
        - ``grid``：行 → 列 → セルの ID の一覧（grid が ``True`` のときだけ）

    Raises:
        UnknownNameError: matrix_id が設定にないとき、または書いた型・リンク・フィールド・値の
            名前がプロジェクトにないとき。
        ConfigError: 値の軸の値の一覧が分からないとき、または filled にコードの条件があるのに
            [code] の設定がないとき。
    """
    matrices: list[Matrix] = list(config.matrices)
    if matrix_id is not None:
        name: str = require_name(
            "観点マトリクス", matrix_id, [matrix.id for matrix in matrices], place="設定ファイル",
        )
        matrices = [matrix for matrix in matrices if matrix.id == name]

    # コードを読むのは、filled にコードの条件があるときだけにします（読む手間を省くため）。
    if code is None and any(code_requirements(matrix.filled) for matrix in matrices):
        if config.code is None:
            raise ConfigError(
                "コードの条件を使う観点マトリクスがありますが、設定ファイルに [code] がありません。"
            )
        code = scan_code(config.code)

    capped: int = max(1, min(MAX_MATRIX_LIMIT, limit))
    results: list[dict[str, Any]] = [_evaluate(store, matrix, capped, grid, code) for matrix in matrices]
    complete: int = sum(1 for result in results if result["complete"])

    report: dict[str, Any] = {
        "config": config.path.as_posix(),
        "summary": {
            "matrices": len(results),
            "complete": complete,
            "incomplete": len(results) - complete,
            "holes": sum(result["hole_count"] for result in results),
            "unfilled": sum(result["unfilled_count"] for result in results),
            "misplaced": sum(result["misplaced_count"] for result in results),
        },
        "matrices": results,
    }
    if not config.matrices:
        report["note"] = (
            "設定ファイルに [[matrices]] がありません。書き方は README の「観点マトリクス」にあります。"
        )
    return report


def matrix_list(config: McpConfig) -> list[dict[str, str]]:
    """設定にある観点マトリクスの id と説明の一覧を返します（describe_project で案内するため）。"""
    return [{"id": matrix.id, "description": matrix.description} for matrix in config.matrices]


def _evaluate(
    store: NeedsStore,
    matrix: Matrix,
    limit: int,
    grid: bool,
    code: CodeIndex | None,
) -> dict[str, Any]:
    """観点マトリクス 1 つを調べます。"""
    prefix: str = f"観点マトリクス「{matrix.id}」の"
    _check_names(store, matrix, prefix)

    # 1. 行と列（軸の中身）を決めます。
    rows: list[str] = _members(store, matrix.rows, f"{prefix}行（rows）")
    columns: list[str] = _members(store, matrix.columns, f"{prefix}列（columns）")
    row_set: set[str] = set(rows)
    column_set: set[str] = set(columns)

    # 2. セルを 1 つずつ、当てはまる組み合わせに置いていきます。
    covering: dict[tuple[str, str], list[str]] = {}  # （行, 列）→ そこに置いたセルの ID
    filled_cells: set[str] = set()
    unfilled: list[dict[str, Any]] = []
    misplaced: list[dict[str, Any]] = []
    cell_count: int = 0
    for need_id in sorted(store.needs):
        cell: dict[str, Any] = store.needs[need_id]
        if not rules.is_selected(cell, matrix.cells):
            continue
        cell_count += 1
        row_keys, row_problem = _coordinates(cell, matrix.rows, rows, row_set, "行")
        column_keys, column_problem = _coordinates(cell, matrix.columns, columns, column_set, "列")
        if row_problem or column_problem:
            # 行か列のどちらかが決まらないセルは、どのマスにも置けません。
            problems: list[str] = [p for p in (row_problem, column_problem) if p]
            misplaced.append({**query.summarize(cell), "reason": "。".join(problems)})
            continue

        # 1 つのセルが、いくつもの行や列を指していてもかまいません（そのすべてのマスに置きます）。
        for row in row_keys:
            for column in column_keys:
                covering.setdefault((row, column), []).append(need_id)

        reason: str | None = None
        if matrix.filled is not None:
            reason = rules.condition_failure(store, cell, matrix.filled, code)
        if reason is None:
            filled_cells.add(need_id)
        else:
            unfilled.append({
                **query.summarize(cell), "rows": row_keys, "columns": column_keys, "reason": reason,
            })

    # 3. すべてのマスを見て、穴（セルがないマス）と、埋まっているマスを数えます。
    holes: list[tuple[str, str]] = [
        (row, column) for row in rows for column in columns if (row, column) not in covering
    ]
    filled_count: int = sum(
        1
        for cells in covering.values()
        if any(cell_id in filled_cells for cell_id in cells)
    )

    result: dict[str, Any] = {
        "id": matrix.id,
        "description": matrix.description,
        "rows": rows,
        "columns": columns,
        "combinations": len(rows) * len(columns),
        "filled": filled_count,
        "complete": not holes and not unfilled and not misplaced,
        "hole_count": len(holes),
        "holes": _group_by_row(holes[:limit]),
        "unfilled_count": len(unfilled),
        "unfilled": unfilled[:limit],
        "misplaced_count": len(misplaced),
        "misplaced": misplaced[:limit],
    }
    if max(len(holes), len(unfilled), len(misplaced)) > limit:
        result["truncated"] = True
    if grid:
        result["grid"] = {
            row: {column: covering.get((row, column), []) for column in columns} for row in rows
        }

    notes: list[str] = []
    if not rows or not columns:
        # 0 件は「表が空」なのではなく、選び方が間違っている可能性が高いので、知らせます。
        notes.append("行か列が 0 件でした。rows と columns の書き方が意図どおりか確かめてください。")
    if cell_count == 0:
        notes.append(
            "セルにする need が 1 つもありません。まだ書いていなければ、すべてのマスが穴になります。"
        )
    if notes:
        result["note"] = " ".join(notes)
    return result


# -----------------------------------------------------------------------------
# 内部で使う小さな関数
# -----------------------------------------------------------------------------

def _check_names(store: NeedsStore, matrix: Matrix, prefix: str) -> None:
    """マトリクスに書いた型・リンク・フィールド・値の名前が、プロジェクトにあるかを確かめます。

    名前を間違えたまま調べると、「行が 0 件」や「すべて穴」のような、間違いに気づきにくい
    結果になってしまうので、先に確かめます。
    """
    schema = store.schema
    for axis, label in ((matrix.rows, "行（rows）"), (matrix.columns, "列（columns）")):
        if isinstance(axis, NeedAxis):
            rules.check_selector_names(store, axis.select, f"{prefix}{label}の")
            require_name(f"{prefix}{label}のリンク", axis.link, schema.links)
            continue
        require_name(f"{prefix}{label}のフィールド", axis.field, [*schema.fields, "tags"])
        # 値を書いたときは、取り得る値（enum）が分かれば、書き間違いがないかも確かめます。
        info = schema.fields.get(axis.field)
        if axis.values and info is not None and info.enum is not None:
            for value in axis.values:
                require_name(f"{prefix}{label}の値", value, info.enum)

    rules.check_selector_names(store, matrix.cells, f"{prefix}セル（cells）の")
    if matrix.filled is not None:
        rules.check_condition_names(store, matrix.filled, f"{prefix}filled の")


def _members(store: NeedsStore, axis: Axis, label: str) -> list[str]:
    """軸の中身（行や列）を決めます。

    need の軸なら、選び方に合う need の ID（ID の順）です。
    値の軸なら、書いた値の一覧か、ubproject.toml でそのフィールドに決めた値（enum）です。
    """
    if isinstance(axis, NeedAxis):
        return [
            need_id for need_id in sorted(store.needs) if rules.is_selected(store.needs[need_id], axis.select)
        ]
    if axis.values:
        return list(axis.values)
    info = store.schema.fields.get(axis.field)
    if info is None or not info.enum:
        raise ConfigError(
            f"{label}: フィールド「{axis.field}」の取り得る値が分かりません。"
            "values = [...] に書くか、ubproject.toml でこのフィールドの enum を決めてください。"
        )
    return list(info.enum)


def _coordinates(
    cell: dict[str, Any],
    axis: Axis,
    members: list[str],
    member_set: set[str],
    label: str,
) -> tuple[list[str], str | None]:
    """セルが、軸のどこ（どの行・どの列）に当たるかを求めます。

    Args:
        cell: セルの need です。
        axis: 軸の指定です。
        members: 軸の中身（行や列の一覧）です。
        member_set: members と同じものを、速く探せるように集合にしたものです。
        label: 「行」か「列」です（理由の文に使います）。

    Returns:
        （当たる行や列の一覧, 1 つも当たらないときの理由）の組です。
        1 つでも当たれば、理由は ``None`` です。指した先の一部が軸に入っていなくても
        （例：検証ケースが、行に入っていない要件も検証している）、間違いとはみなしません。
    """
    if isinstance(axis, NeedAxis):
        # need の一部分（"ID.part"）を指すリンクもあるので、"." より前で need 本体を探します。
        targets: list[str] = [str(target).split(".", 1)[0] for target in cell.get(axis.link) or []]
        found: list[str] = list(dict.fromkeys(target for target in targets if target in member_set))
        if found:
            return found, None
        if not targets:
            return [], f"{label}へのリンク（{axis.link}）がありません"
        return [], (
            f"{label}へのリンク（{axis.link}）の先（{', '.join(targets)}）は、{label}の need ではありません"
        )

    raw: Any = cell.get(axis.field)
    items: list[Any] = raw if isinstance(raw, list) else ([] if query.is_empty(raw) else [raw])
    values: list[str] = [str(item).strip() for item in items if str(item).strip()]
    found = list(dict.fromkeys(value for value in values if value in member_set))
    if found:
        return found, None
    if not values:
        return [], f"{label}のフィールド（{axis.field}）が空です"
    return [], (
        f"{label}のフィールド（{axis.field}）の値「{', '.join(values)}」は、{label}にありません"
        f"（{label}: {', '.join(members)}）"
    )


def _group_by_row(holes: list[tuple[str, str]]) -> dict[str, list[str]]:
    """穴の一覧を、「行 → その行で穴になっている列」の形にまとめます（読みやすくするため）。"""
    grouped: dict[str, list[str]] = {}
    for row, column in holes:
        grouped.setdefault(row, []).append(column)
    return grouped
