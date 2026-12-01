"""matrices.py のテストです。観点マトリクスの穴・埋まっていないセル・置き場所のないセルを確かめます。

ここでは主に、SWE.5 の観点マトリクスに似せた小さなストアを手で組み立てて使います。
fixture の needs.json には、まだこの形の need がないためです（本体の SWE.5 で形を決めます）。

手で組み立てるストア（インタフェース × ガイドワード）の中身::

              no            more            less             late
    SWIF_001  VP_001(検証)   VP_003(空)       VP_008(理由)      VP_002(理由)
    SWIF_002  VP_004(検証)   ―（穴）          VP_008(理由)      ―（穴）

    置き場所のないセル：VP_005（列の値が「lat」）、VP_006（行へのリンクがない）、
                        VP_007（行の先が廃止の SWIF_003）

サンプルプロジェクトの設定ファイルにある「要件 × 検証環境」（検証ケース自身がセル）も、
両方の版の needs.json で確かめます。
"""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from sphinx_needs_mcp import matrices
from sphinx_needs_mcp.code import CodeIndex
from sphinx_needs_mcp.config import ConfigError, McpConfig, load_config
from sphinx_needs_mcp.schema import FieldInfo, LinkType, NeedType, ProjectSchema, UnknownNameError
from sphinx_needs_mcp.store import NeedsStore

# -----------------------------------------------------------------------------
# テスト用のストアと設定
# -----------------------------------------------------------------------------

#: SWE5_MATRIX の filled の行です（filled を外して試すテストで使います）。
FILLED_LINE: str = (
    'filled = { any_of = [{ incoming = "verifies", linked_type = "swtest" }, { field = "rationale" }] }\n'
)

#: 手で組み立てるストアの観点マトリクスです（README の例とほぼ同じ書き方です）。
SWE5_MATRIX: str = """
[[matrices]]
id = "interface-x-guideword"
description = "インタフェース × ガイドワード"
rows = { select = { type = "swif", exclude_status = "obsolete" }, link = "concerns" }
columns = { field = "guideword" }
cells = { type = "swvp" }
filled = { any_of = [{ incoming = "verifies", linked_type = "swtest" }, { field = "rationale" }] }
"""


def need(need_id: str, need_type: str, **fields: Any) -> dict[str, Any]:
    """テスト用の need を 1 つ作ります（タイトルは ID と同じにします）。"""
    return {"id": need_id, "type": need_type, "title": need_id, "status": "draft", **fields}


def make_swe5_store() -> NeedsStore:
    """インタフェース × ガイドワードの観点マトリクスを持つ、小さなストアを作ります。

    逆リンク（concerns_back・verifies_back）も、sphinx-needs が作るのと同じように手で書きます。
    """
    needs: dict[str, dict[str, Any]] = {
        "SWIF_001": need("SWIF_001", "swif", status="approved",
                         concerns_back=["VP_001", "VP_002", "VP_003", "VP_008"]),
        "SWIF_002": need("SWIF_002", "swif", concerns_back=["VP_004", "VP_005", "VP_008"]),
        "SWIF_003": need("SWIF_003", "swif", status="obsolete", concerns_back=["VP_007"]),
        # 検証ケースから参照されているセル（埋まっている）
        "VP_001": need("VP_001", "swvp", concerns=["SWIF_001"], guideword="no", verifies_back=["TC_001"]),
        "VP_004": need("VP_004", "swvp", concerns=["SWIF_002"], guideword="no", verifies_back=["TC_002"]),
        # 確かめない理由が書いてあるセル（埋まっている）。VP_008 は 2 つの行を指しています
        "VP_002": need("VP_002", "swvp", concerns=["SWIF_001"], guideword="late",
                       rationale="割り込みで受け取るので、周期より遅れることはない"),
        "VP_008": need("VP_008", "swvp", concerns=["SWIF_001", "SWIF_002"], guideword="less",
                       rationale="値の範囲は型で決まっている"),
        # セルはあるが、検証ケースも理由もない（埋まっていない）
        "VP_003": need("VP_003", "swvp", concerns=["SWIF_001"], guideword="more"),
        # どの組み合わせにも当てはまらないセル
        "VP_005": need("VP_005", "swvp", concerns=["SWIF_002"], guideword="lat"),
        "VP_006": need("VP_006", "swvp", guideword="less"),
        "VP_007": need("VP_007", "swvp", concerns=["SWIF_003"], guideword="less"),
        # 検証ケース
        "TC_001": need("TC_001", "swtest", verifies=["VP_001"]),
        "TC_002": need("TC_002", "swtest", verifies=["VP_004"]),
    }
    schema = ProjectSchema(
        types={name: NeedType(name, name) for name in ("swif", "swvp", "swtest")},
        links={
            "concerns": LinkType("concerns", "concerns", "is concerned by"),
            "verifies": LinkType("verifies", "verifies", "is verified by"),
        },
        fields={
            "status": FieldInfo("status", enum=("draft", "approved", "obsolete")),
            "guideword": FieldInfo("guideword", enum=("no", "more", "less", "late")),
            "rationale": FieldInfo("rationale"),
        },
    )
    return NeedsStore(needs=needs, schema=schema)


def make_config(tmp_path: Path, text: str) -> McpConfig:
    """一時フォルダに設定ファイルを書いて読み込みます。"""
    path = tmp_path / "sphinx-needs-mcp.toml"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


def check(
    tmp_path: Path,
    text: str = SWE5_MATRIX,
    store: NeedsStore | None = None,
    **options: Any,
) -> dict[str, Any]:
    """手で組み立てたストアで、観点マトリクスを 1 つ調べた結果を返します。"""
    report = matrices.check_matrices(store or make_swe5_store(), make_config(tmp_path, text), **options)
    return report["matrices"][0]


def ids(items: list[dict[str, Any]]) -> list[str]:
    return [item["id"] for item in items]


# -----------------------------------------------------------------------------
# インタフェース × ガイドワード（セルを need にする形）
# -----------------------------------------------------------------------------

def test_holes_unfilled_and_misplaced_are_found(tmp_path: Path) -> None:
    result = check(tmp_path)
    # 廃止（obsolete）の SWIF_003 は、行に入れません。列は ubproject.toml の enum の順です。
    assert result["rows"] == ["SWIF_001", "SWIF_002"]
    assert result["columns"] == ["no", "more", "less", "late"]
    assert (result["combinations"], result["filled"]) == (8, 5)
    assert result["complete"] is False

    assert result["hole_count"] == 2
    assert result["holes"] == {"SWIF_002": ["more", "late"]}

    assert result["unfilled_count"] == 1
    assert ids(result["unfilled"]) == ["VP_003"]
    assert result["unfilled"][0]["rows"] == ["SWIF_001"]
    assert result["unfilled"][0]["columns"] == ["more"]
    assert result["unfilled"][0]["reason"] == (
        "どれも満たしていません: swtest からの verifies で参照されていません（1 件以上必要です）。"
        "rationale に値が入っていません"
    )

    assert result["misplaced_count"] == 3
    reasons = {item["id"]: item["reason"] for item in result["misplaced"]}
    assert reasons == {
        "VP_005": "列のフィールド（guideword）の値「lat」は、列にありません（列: no, more, less, late）",
        "VP_006": "行へのリンク（concerns）がありません",
        "VP_007": "行へのリンク（concerns）の先（SWIF_003）は、行の need ではありません",
    }


def test_summary_adds_up_the_matrices(tmp_path: Path) -> None:
    report = matrices.check_matrices(make_swe5_store(), make_config(tmp_path, SWE5_MATRIX))
    assert report["summary"] == {
        "matrices": 1, "complete": 0, "incomplete": 1, "holes": 2, "unfilled": 1, "misplaced": 3,
    }
    assert report["config"].endswith("sphinx-needs-mcp.toml")


def test_grid_shows_cells_per_square(tmp_path: Path) -> None:
    """grid では、1 つのセル（VP_008）が 2 つの行の less に置かれていることも分かります。"""
    grid = check(tmp_path, grid=True)["grid"]
    assert grid["SWIF_001"] == {"no": ["VP_001"], "more": ["VP_003"], "less": ["VP_008"], "late": ["VP_002"]}
    assert grid["SWIF_002"] == {"no": ["VP_004"], "more": [], "less": ["VP_008"], "late": []}
    assert "grid" not in check(tmp_path)  # 頼まなければ返しません（結果が大きくなるため）


def test_without_filled_any_cell_fills_its_square(tmp_path: Path) -> None:
    """filled を書かなければ、セルがあるだけで埋まっているとみなします。"""
    result = check(tmp_path, SWE5_MATRIX.replace(FILLED_LINE, ""))
    assert (result["filled"], result["unfilled_count"]) == (6, 0)


def test_explicit_values_limit_the_columns(tmp_path: Path) -> None:
    """values を書くと、enum の一部だけを列にできます（書いた順に並びます）。"""
    result = check(tmp_path, SWE5_MATRIX.replace(
        'columns = { field = "guideword" }', 'columns = { field = "guideword", values = ["late", "no"] }',
    ))
    assert result["columns"] == ["late", "no"]
    assert result["holes"] == {"SWIF_002": ["late"]}
    # 列から外した more・less のセルは、どのマスにも置けないので misplaced になります。
    # 表の外の need をセルに選ばないように、cells の where で絞ってください。
    assert {"VP_003", "VP_008"} <= set(ids(result["misplaced"]))


def test_limit_cuts_the_lists_but_not_the_counts(tmp_path: Path) -> None:
    result = check(tmp_path, limit=1)
    assert result["holes"] == {"SWIF_002": ["more"]}
    assert len(result["misplaced"]) == 1
    assert (result["hole_count"], result["misplaced_count"]) == (2, 3)
    assert result["truncated"] is True
    assert "truncated" not in check(tmp_path)


def test_a_complete_matrix(tmp_path: Path) -> None:
    """穴・空のセル・置き場所のないセルを取り除き、列を no と less にすると、表は完成しています。"""
    keep = {"SWIF_001", "SWIF_002", "VP_001", "VP_004", "VP_008", "TC_001", "TC_002"}
    store = make_swe5_store()
    store = dataclasses.replace(store, needs={k: v for k, v in store.needs.items() if k in keep})
    result = check(tmp_path, SWE5_MATRIX.replace(
        'columns = { field = "guideword" }', 'columns = { field = "guideword", values = ["no", "less"] }',
    ), store=store)
    assert result["complete"] is True
    assert (result["combinations"], result["filled"]) == (4, 4)
    assert (result["hole_count"], result["unfilled_count"], result["misplaced_count"]) == (0, 0, 0)


# -----------------------------------------------------------------------------
# ほかの形のマトリクス
# -----------------------------------------------------------------------------

def make_state_store() -> NeedsStore:
    """状態 × イベント（行も列も need）のストアを作ります。"""
    needs: dict[str, dict[str, Any]] = {
        "ST_IDLE": need("ST_IDLE", "state"),
        "ST_RUN": need("ST_RUN", "state"),
        "EV_START": need("EV_START", "event"),
        "EV_STOP": need("EV_STOP", "event"),
        "TR_001": need("TR_001", "trans", in_state=["ST_IDLE"], on_event=["EV_START"]),
        # "ID.part" のように need の一部分を指すリンクも、need 本体として扱います
        "TR_002": need("TR_002", "trans", in_state=["ST_RUN.entry"], on_event=["EV_STOP"]),
    }
    schema = ProjectSchema(
        types={name: NeedType(name, name) for name in ("state", "event", "trans")},
        links={
            "in_state": LinkType("in_state", "in state", "has transition"),
            "on_event": LinkType("on_event", "on event", "triggers"),
        },
        fields={},
    )
    return NeedsStore(needs=needs, schema=schema)


def test_state_x_event_uses_needs_on_both_axes(tmp_path: Path) -> None:
    config = make_config(tmp_path, """
[[matrices]]
id = "state-x-event"
rows = { select = { type = "state" }, link = "in_state" }
columns = { select = { type = "event" }, link = "on_event" }
cells = { type = "trans" }
""")
    result = matrices.check_matrices(make_state_store(), config)["matrices"][0]
    assert result["columns"] == ["EV_START", "EV_STOP"]
    assert result["holes"] == {"ST_IDLE": ["EV_STOP"], "ST_RUN": ["EV_START"]}
    assert result["filled"] == 2


def test_values_on_both_axes(tmp_path: Path) -> None:
    """行も列もフィールドの値で作れます（ここでは values で値を決めます）。"""
    store = NeedsStore(
        needs={
            "C_1": need("C_1", "cell", mode="normal", guideword="no"),
            "C_2": need("C_2", "cell", mode=["normal", "degraded"], guideword="late"),
        },
        schema=ProjectSchema(
            types={"cell": NeedType("cell", "cell")},
            links={},
            fields={"mode": FieldInfo("mode"), "guideword": FieldInfo("guideword")},
        ),
    )
    config = make_config(tmp_path, """
[[matrices]]
id = "mode-x-guideword"
rows = { field = "mode", values = ["normal", "degraded"] }
columns = { field = "guideword", values = ["no", "late"] }
cells = { type = "cell" }
""")
    result = matrices.check_matrices(store, config)["matrices"][0]
    # リストの値（C_2 の mode）は、その値すべての行に置きます。
    assert result["holes"] == {"degraded": ["no"]}
    assert result["filled"] == 3


def test_sample_project_requirement_x_environment(store: NeedsStore, config: McpConfig) -> None:
    """サンプルの「要件 × 検証環境」：検証ケース自身がセルです（両方の版の needs.json で確かめます）。"""
    result = matrices.check_matrices(store, config, grid=True)["matrices"][0]
    assert result["id"] == "swreq-x-environment"
    assert result["rows"] == ["SWR_001", "SWR_002", "SWR_003"]  # 廃止の SWR_004 は入れません
    assert result["columns"] == ["host", "target"]
    assert (result["combinations"], result["filled"]) == (6, 3)
    assert result["holes"] == {"SWR_002": ["host", "target"], "SWR_003": ["target"]}
    assert result["grid"]["SWR_001"] == {"host": ["SWV_002"], "target": ["SWV_001"]}
    assert result["misplaced"] == []


# -----------------------------------------------------------------------------
# 名前の間違いと、設定の不足
# -----------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        pytest.param(
            'link = "concerns"', 'link = "concern"',
            "観点マトリクス「interface-x-guideword」の行（rows）のリンク「concern」", id="row-link",
        ),
        pytest.param(
            'columns = { field = "guideword" }', 'columns = { field = "guidword" }',
            "列（columns）のフィールド「guidword」", id="column-field",
        ),
        pytest.param(
            'columns = { field = "guideword" }', 'columns = { field = "guideword", values = ["lat"] }',
            "列（columns）の値「lat」", id="column-value-not-in-enum",
        ),
        pytest.param(
            'type = "swif"', 'type = "swiff"',
            "行（rows）の need の型「swiff」", id="row-type",
        ),
        pytest.param(
            'cells = { type = "swvp" }', 'cells = { type = "swpv" }',
            "セル（cells）の need の型「swpv」", id="cell-type",
        ),
        pytest.param(
            '{ field = "rationale" }', '{ field = "rational" }',
            "filled のフィールド「rational」", id="filled-field",
        ),
    ],
)
def test_wrong_names_are_reported(tmp_path: Path, before: str, after: str, message: str) -> None:
    with pytest.raises(UnknownNameError, match=message):
        check(tmp_path, SWE5_MATRIX.replace(before, after))


def test_value_axis_needs_values_or_enum(tmp_path: Path) -> None:
    """rationale には取り得る値（enum）がないので、values を書かないと列が決まりません。"""
    with pytest.raises(ConfigError, match="フィールド「rationale」の取り得る値が分かりません"):
        check(tmp_path, SWE5_MATRIX.replace('field = "guideword"', 'field = "rationale"'))


def test_unknown_matrix_id_suggests_close_names(tmp_path: Path) -> None:
    with pytest.raises(UnknownNameError, match="近い候補: interface-x-guideword"):
        check(tmp_path, matrix_id="interface-x-guidword")


def test_matrix_id_selects_one_matrix(tmp_path: Path) -> None:
    text = SWE5_MATRIX + SWE5_MATRIX.replace('id = "interface-x-guideword"', 'id = "second"')
    report = matrices.check_matrices(make_swe5_store(), make_config(tmp_path, text), matrix_id="second")
    assert [result["id"] for result in report["matrices"]] == ["second"]


def test_notes_for_empty_rows_and_no_cells(tmp_path: Path) -> None:
    result = check(tmp_path, SWE5_MATRIX.replace('type = "swif"', 'type = "swtest"').replace(
        'cells = { type = "swvp" }', 'cells = { type = "swvp", status = "approved" }',
    ).replace('link = "concerns"', 'link = "verifies"'))
    assert result["rows"] == ["TC_001", "TC_002"]
    assert "セルにする need が 1 つもありません" in result["note"]

    empty = check(tmp_path, SWE5_MATRIX.replace(
        'exclude_status = "obsolete"', 'status = "approved", where = { guideword = "no" }',
    ))
    assert empty["rows"] == []
    assert "行か列が 0 件でした" in empty["note"]


def test_config_without_matrices_explains_how_to_write_them(store: NeedsStore, config: McpConfig) -> None:
    without = McpConfig(path=config.path)
    report = matrices.check_matrices(store, without)
    assert report["matrices"] == []
    assert "[[matrices]] がありません" in report["note"]


def test_code_condition_in_filled_uses_the_code_index(tmp_path: Path) -> None:
    """filled にコードの条件を書いたときは、渡したコードの索引を使います。

    渡す索引にタグが 1 つもないので、どのセルも埋まっていないことになります。
    """
    text = SWE5_MATRIX.replace(FILLED_LINE, 'filled = { code = "satisfies" }\n') + '[code]\npaths = ["src"]\n'
    config = make_config(tmp_path, text)
    assert config.code is not None
    result = matrices.check_matrices(make_swe5_store(), config, code=CodeIndex(config=config.code))
    # 置き場所のある 5 つのセル（VP_001・002・003・004・008）が、どれも埋まっていません。
    assert result["matrices"][0]["unfilled_count"] == 5
    assert result["matrices"][0]["unfilled"][0]["reason"] == (
        "コードの @satisfies で参照されていません（1 か所以上必要です）"
    )


def test_matrix_list(config: McpConfig) -> None:
    assert matrices.matrix_list(config) == [{
        "id": "swreq-x-environment",
        "description": "ソフトウェア要件は、ホストと実機の両方で検証すること",
    }]
