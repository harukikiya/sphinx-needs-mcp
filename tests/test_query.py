"""query.py のテストです。取得・検索・トレース・影響範囲・集計・コードからの逆引きの結果を確かめます。

サンプルプロジェクトのつながりは次のとおりです（矢印はリンクの向き）::

    SYS_001 ← refines ─ SWR_001 ← verifies ─ SWV_001
                     └─ SWR_002                 SWV_002（SWR_001 と SWR_003 を verifies）
    SYS_002 ← refines ─ SWR_003
                     └─ SWR_004（obsolete）
    SYS_003（派生する要件なし）

わざと「検証ケースのない SWR_002」と「派生要件のない SYS_003」を入れてあります。
コードのタグ（tests/fixtures/sample_project の src と unittest）は、test_code.py の先頭に一覧があります。
"""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from sphinx_needs_mcp import query
from sphinx_needs_mcp.code import CodeIndex, scan_code
from sphinx_needs_mcp.config import CodeConfig
from sphinx_needs_mcp.query import NeedNotFoundError
from sphinx_needs_mcp.schema import LinkType, NeedType, ProjectSchema, UnknownNameError
from sphinx_needs_mcp.store import NeedsStore

from .conftest import SAMPLE_PROJECT


def make_store(needs: dict[str, dict[str, Any]]) -> NeedsStore:
    """テスト用に、refines リンクだけを持つ小さなストアを手で組み立てます。

    fixture では作りにくい状況（リンク先がない、リンクが輪になっている）を試すときに使います。
    """
    schema = ProjectSchema(
        types={"req": NeedType("req", "要件")},
        links={"refines": LinkType("refines", "refines", "refined by")},
        fields={},
    )
    return NeedsStore(needs=needs, schema=schema)


def ids(items: list[dict[str, Any]]) -> list[str]:
    """一覧から ID だけを取り出します（結果を比べやすくするため）。"""
    return [item["id"] for item in items]


# -----------------------------------------------------------------------------
# describe_project
# -----------------------------------------------------------------------------

def test_describe_lists_types_with_counts(store: NeedsStore) -> None:
    result = query.describe_project(store)
    assert result["total"] == 9
    counts = {t["name"]: t["count"] for t in result["types"]}
    assert counts == {"sysreq": 3, "swreq": 4, "swverif": 2}
    swreq = next(t for t in result["types"] if t["name"] == "swreq")
    assert swreq["prefix"] == "SWR_"


def test_describe_hides_unused_builtin_links(store: NeedsStore) -> None:
    """使われていない組み込みのリンク（links や parent_needs）は表示しません。"""
    links = {link["name"]: link for link in query.describe_project(store)["links"]}
    assert set(links) == {"refines", "verifies"}
    assert links["verifies"]["incoming"] == "verified by"
    assert links["verifies"]["count"] == 3  # SWV_001 → 1 本、SWV_002 → 2 本


def test_describe_shows_enum_when_known(store: NeedsStore) -> None:
    fields = {f["name"]: f for f in query.describe_project(store)["fields"]}
    assert fields["environment"]["enum"] == ["host", "target", "ci", "review"]


def test_describe_shows_used_values_when_enum_is_unknown(bare_store: NeedsStore) -> None:
    """ubproject.toml がないときは、実際に使われている値を見本として返します。"""
    fields = {f["name"]: f for f in query.describe_project(bare_store)["fields"]}
    assert "enum" not in fields["layer"]
    assert fields["layer"]["values"] == ["driver", "service"]


# -----------------------------------------------------------------------------
# get_need
# -----------------------------------------------------------------------------

def test_get_need_returns_links_in_both_directions(store: NeedsStore) -> None:
    detail = query.get_need(store, "SWR_001")
    assert detail["title"] == "温度センサを読む"
    assert detail["type_title"] == "ソフトウェア要件"
    assert detail["tags"] == ["sensor"]
    assert detail["fields"] == {"layer": "driver"}  # status は要約側にあるので fields には入れません
    assert detail["links"] == {
        "outgoing": {"refines": ["SYS_001"]},
        "incoming": {"verifies": ["SWV_001", "SWV_002"]},
    }
    assert detail["source"].startswith("docs/software.md:")


def test_get_need_drops_internal_fields(store: NeedsStore) -> None:
    """sphinx-needs の内部用のフィールドは返しません。"""
    detail = query.get_need(store, "SWR_001")
    for internal in ("jinja_content", "layout", "style", "is_external", "sections"):
        assert internal not in detail


def test_get_need_ignores_case(store: NeedsStore) -> None:
    assert query.get_need(store, " swr_001 ")["id"] == "SWR_001"


def test_get_need_lists_code_locations(store: NeedsStore, code_index: CodeIndex) -> None:
    """コードのタグの索引を渡すと、この need を参照しているコードの場所が、タグの名前ごとに付きます。"""
    detail = query.get_need(store, "SWR_001", code=code_index)
    assert detail["code"] == {
        "satisfies": ["src/can_frame.c:13", "src/temp_sensor.c:11", "src/temp_sensor.h:14"],
        "verifies": ["unittest/test_temp_sensor.c:12"],
    }


def test_get_need_has_no_code_key_without_references(store: NeedsStore, code_index: CodeIndex) -> None:
    assert "code" not in query.get_need(store, "SWR_001")
    # 索引があっても、コードから参照されていない need には付けません。
    assert "code" not in query.get_need(store, "SWR_002", code=code_index)


def test_unknown_id_suggests_close_ids(store: NeedsStore) -> None:
    with pytest.raises(NeedNotFoundError, match="近い ID: SWR_00"):
        query.get_need(store, "SWR_005")


def test_dead_links_are_reported() -> None:
    """リンク先が存在しない ID は dead_links として知らせます。"""
    store = make_store({
        "A": {"id": "A", "type": "req", "title": "A", "refines": ["B", "NONE"]},
        "B": {"id": "B", "type": "req", "title": "B", "refines_back": ["A"]},
    })
    assert query.get_need(store, "A")["dead_links"] == ["NONE"]
    assert query.status_report(store)["dead_links"] == {"A": ["NONE"]}


def test_link_to_a_need_part_is_not_dead() -> None:
    """「B.part」のように need の一部分を指すリンクは、B があれば存在するとみなします。"""
    store = make_store({
        "A": {"id": "A", "type": "req", "title": "A", "refines": ["B.part"]},
        "B": {"id": "B", "type": "req", "title": "B"},
    })
    assert "dead_links" not in query.get_need(store, "A")


# -----------------------------------------------------------------------------
# search_needs
# -----------------------------------------------------------------------------

def test_search_combines_type_and_status(store: NeedsStore) -> None:
    result = query.search_needs(store, need_type="swreq", status="approved")
    assert ids(result["needs"]) == ["SWR_001", "SWR_002"]


def test_search_by_project_field(store: NeedsStore) -> None:
    result = query.search_needs(store, where={"environment": "host"})
    assert ids(result["needs"]) == ["SWV_002"]


def test_search_by_tag_checks_membership(store: NeedsStore) -> None:
    result = query.search_needs(store, where={"tags": "sensor"})
    assert ids(result["needs"]) == ["SWR_001"]


def test_search_text_ignores_case(store: NeedsStore) -> None:
    result = query.search_needs(store, text="can")
    assert ids(result["needs"]) == ["SWR_003", "SWV_002", "SYS_002"]


def test_search_truncates_at_limit(store: NeedsStore) -> None:
    result = query.search_needs(store, limit=2)
    assert result["count"] == 9
    assert len(result["needs"]) == 2
    assert result["truncated"] is True


def test_search_rejects_unknown_type(store: NeedsStore) -> None:
    """名前を間違えたときは「0 件」ではなく、候補付きのエラーにします。"""
    with pytest.raises(UnknownNameError, match="近い候補: swreq"):
        query.search_needs(store, need_type="swr")


def test_search_rejects_unknown_field(store: NeedsStore) -> None:
    with pytest.raises(UnknownNameError, match="近い候補: layer"):
        query.search_needs(store, where={"layr": "driver"})


def test_search_rejects_status_outside_enum(store: NeedsStore) -> None:
    with pytest.raises(UnknownNameError, match="近い候補: approved"):
        query.search_needs(store, status="aproved")


def test_search_accepts_any_status_when_enum_is_unknown(bare_store: NeedsStore) -> None:
    """列挙値が分からないときは確かめようがないので、そのまま探します（結果は 0 件）。"""
    assert query.search_needs(bare_store, status="aproved")["count"] == 0


# -----------------------------------------------------------------------------
# trace
# -----------------------------------------------------------------------------

def test_trace_down_reaches_verification(store: NeedsStore) -> None:
    result = query.trace(store, "SYS_001", direction="down")
    depth_of = {item["id"]: item["depth"] for item in result["downstream"]}
    assert depth_of == {"SWR_001": 1, "SWR_002": 1, "SWV_001": 2, "SWV_002": 2}
    assert "upstream" not in result


def test_trace_up_reaches_system_requirements(store: NeedsStore) -> None:
    result = query.trace(store, "SWV_002", direction="up")
    found = {item["id"]: (item["via"], item["from"], item["depth"]) for item in result["upstream"]}
    assert found == {
        "SWR_001": ("verifies", "SWV_002", 1),
        "SWR_003": ("verifies", "SWV_002", 1),
        "SYS_001": ("refines", "SWR_001", 2),
        "SYS_002": ("refines", "SWR_003", 2),
    }


def test_trace_can_follow_only_some_links(store: NeedsStore) -> None:
    result = query.trace(store, "SYS_001", direction="down", link_types=["refines"])
    assert ids(result["downstream"]) == ["SWR_001", "SWR_002"]


def test_trace_respects_max_depth(store: NeedsStore) -> None:
    result = query.trace(store, "SYS_001", direction="down", max_depth=1)
    assert ids(result["downstream"]) == ["SWR_001", "SWR_002"]


def test_trace_rejects_unknown_link(store: NeedsStore) -> None:
    with pytest.raises(UnknownNameError, match="近い候補: refines"):
        query.trace(store, "SYS_001", link_types=["refine"])


def test_trace_stops_on_cycles() -> None:
    """リンクが輪になっていても、同じ need を二度数えずに止まります。"""
    store = make_store({
        "A": {"id": "A", "type": "req", "title": "A", "refines": ["B"], "refines_back": ["B"]},
        "B": {"id": "B", "type": "req", "title": "B", "refines": ["A"], "refines_back": ["A"]},
    })
    result = query.trace(store, "A", direction="up", max_depth=10)
    assert ids(result["upstream"]) == ["B"]


# -----------------------------------------------------------------------------
# impact
# -----------------------------------------------------------------------------

def test_impact_collects_downstream_of_a_change(store: NeedsStore) -> None:
    result = query.impact(store, ["SYS_001"])
    assert ids(result["changed"]) == ["SYS_001"]
    assert [(i["id"], i["depth"], i["via"], i["from"]) for i in result["impacted"]] == [
        ("SWR_001", 1, "refines", "SYS_001"),
        ("SWR_002", 1, "refines", "SYS_001"),
        ("SWV_001", 2, "verifies", "SWR_001"),
        ("SWV_002", 2, "verifies", "SWR_001"),
    ]
    assert result["total"] == 4
    assert result["counts"] == {"swreq": 2, "swverif": 2}
    assert "not_found" not in result
    assert "code_files" not in result  # コードの索引を渡していないので、ありません


def test_impact_merges_several_changes_without_duplicates(store: NeedsStore) -> None:
    """SWV_002 は SWR_001 と SWR_003 の両方を検証しているので、SYS_001 からも SYS_002 からも届きます。"""
    result = query.impact(store, ["SYS_002", "SYS_001"])
    assert ids(result["changed"]) == ["SYS_001", "SYS_002"]
    assert ids(result["impacted"]) == ["SWR_001", "SWR_002", "SWR_003", "SWR_004", "SWV_001", "SWV_002"]
    swv_002 = next(item for item in result["impacted"] if item["id"] == "SWV_002")
    assert swv_002["reached_from"] == ["SYS_001", "SYS_002"]
    # 同じ近さの道が 2 つあるときは、ID が先の変更（SYS_001）から来た道を残します。
    assert swv_002["from"] == "SWR_001"


def test_impact_does_not_list_changed_needs(store: NeedsStore) -> None:
    """変更した need 同士がつながっていても、変更した need は impacted に入れません。"""
    result = query.impact(store, ["SYS_001", "SWR_001"])
    assert "SWR_001" not in ids(result["impacted"])
    swv_001 = next(item for item in result["impacted"] if item["id"] == "SWV_001")
    # SWV_001 へは SWR_001 から 1 段、SYS_001 から 2 段で届くので、近いほうの道を残します。
    assert (swv_001["depth"], swv_001["from"]) == (1, "SWR_001")
    assert swv_001["reached_from"] == ["SWR_001", "SYS_001"]


def test_impact_ignores_case_and_duplicates(store: NeedsStore) -> None:
    result = query.impact(store, ["sys_001", "SYS_001", " SYS_001 "])
    assert ids(result["changed"]) == ["SYS_001"]
    assert result["total"] == 4
    assert all(item["reached_from"] == ["SYS_001"] for item in result["impacted"])


def test_impact_can_limit_links_and_depth(store: NeedsStore) -> None:
    assert ids(query.impact(store, ["SYS_001"], link_types=["refines"])["impacted"]) == ["SWR_001", "SWR_002"]
    assert ids(query.impact(store, ["SYS_001"], max_depth=1)["impacted"]) == ["SWR_001", "SWR_002"]
    with pytest.raises(UnknownNameError, match="近い候補: refines"):
        query.impact(store, ["SYS_001"], link_types=["refine"])


def test_impact_reports_unknown_ids_with_hints(store: NeedsStore) -> None:
    result = query.impact(store, ["SWR_005", "SYS_002"])
    assert ids(result["changed"]) == ["SYS_002"]
    assert [item["id"] for item in result["not_found"]] == ["SWR_005"]
    assert "近い ID" in result["not_found"][0]["message"]
    assert "linked_from" not in result["not_found"][0]  # どの need からもリンクされていません


def test_impact_of_a_deleted_need_follows_dangling_links(store: NeedsStore) -> None:
    """削除した need の ID でも、まだその ID にリンクしている need（リンク切れ）を集めます。"""
    # SWR_001 を消したあとの needs.json の代わりに、ストアから SWR_001 だけを取り除きます。
    deleted = dataclasses.replace(store, needs={k: v for k, v in store.needs.items() if k != "SWR_001"})
    result = query.impact(deleted, ["SWR_001"])
    assert result["changed"] == []
    assert result["not_found"][0]["linked_from"] == ["SWV_001", "SWV_002"]
    assert "それらのリンクも直す必要があります" in result["not_found"][0]["message"]
    assert [(i["id"], i["depth"], i["via"], i["from"]) for i in result["impacted"]] == [
        ("SWV_001", 1, "verifies", "SWR_001"),
        ("SWV_002", 1, "verifies", "SWR_001"),
    ]


def test_impact_of_a_deleted_need_goes_further_down() -> None:
    """リンク切れの need から先も、ふつうにたどります（A は削除済み、B は A を、C は B を詳細化）。"""
    store = make_store({
        "B": {"id": "B", "type": "req", "title": "B", "refines": ["A"], "refines_back": ["C"]},
        "C": {"id": "C", "type": "req", "title": "C", "refines": ["B"]},
    })
    result = query.impact(store, ["A"])
    assert [(i["id"], i["depth"], i["from"]) for i in result["impacted"]] == [("B", 1, "A"), ("C", 2, "B")]
    assert ids(query.impact(store, ["A"], max_depth=1)["impacted"]) == ["B"]


def test_impact_lists_related_code_files(store: NeedsStore, code_index: CodeIndex) -> None:
    result = query.impact(store, ["SYS_002"], code=code_index)
    assert result["code_files"] == [
        {"path": "src/can_frame.c", "needs": ["SWR_003"]},
        {"path": "src/old_protocol.c", "needs": ["SWR_004"]},
    ]


def test_impact_code_files_include_deleted_ids(store: NeedsStore, code_index: CodeIndex) -> None:
    """消した need をまだ参照しているコードも、直す必要があるので知らせます。"""
    result = query.impact(store, ["SWR_999"], code=code_index)
    assert result["code_files"] == [{"path": "src/old_protocol.c", "needs": ["SWR_999"]}]


def test_impact_of_nothing_is_empty(store: NeedsStore) -> None:
    assert query.impact(store, [" "]) == {"changed": [], "total": 0, "counts": {}, "impacted": []}


# -----------------------------------------------------------------------------
# status_report
# -----------------------------------------------------------------------------

def test_report_counts_by_type_and_status(store: NeedsStore) -> None:
    counts = query.status_report(store)["counts"]
    assert counts == {
        "sysreq": {"approved": 2, "draft": 1},
        "swreq": {"approved": 2, "draft": 1, "obsolete": 1},
        "swverif": {"draft": 2},
    }


def test_report_shows_link_coverage(store: NeedsStore) -> None:
    """「受けている数」が型の件数より少なければ、つながっていない need があると分かります。"""
    coverage = query.status_report(store)["link_coverage"]
    # SWR_001 と SWR_003 だけが検証ケースから参照されています（4 件中 2 件）。
    assert coverage["swreq"]["verifies"] == {"outgoing": 0, "incoming": 2, "of": 4}
    # SYS_003 には派生する要件がありません（3 件中 2 件）。
    assert coverage["sysreq"]["refines"] == {"outgoing": 0, "incoming": 2, "of": 3}


def test_report_without_dead_links_has_no_key(store: NeedsStore) -> None:
    assert "dead_links" not in query.status_report(store)


# -----------------------------------------------------------------------------
# needs_in_code
# -----------------------------------------------------------------------------

def test_needs_in_code_overview(store: NeedsStore, code_index: CodeIndex) -> None:
    overview = query.needs_in_code(store, code_index)
    assert overview["paths"] == ["src", "unittest"]
    assert (overview["files"], overview["tags"]) == (5, 8)
    # swreq は、@satisfies から SWR_001・SWR_003・SWR_004 の 3 件、@verifies から SWR_001 の 1 件です。
    assert overview["needs_with_code"] == {
        "swreq": {"satisfies": 3, "verifies": 1, "of": 4},
        "swverif": {"satisfies": 0, "verifies": 0, "of": 2},
        "sysreq": {"satisfies": 0, "verifies": 0, "of": 3},
    }
    assert overview["problems"] == [
        {"location": "src/old_protocol.c:17", "problem": "needs.json にない ID です: SWR_999"},
        {
            "location": "src/old_protocol.c:18",
            "problem": "ID の形になっていません: swr_003（SWR_003 のことかもしれません）",
        },
        {"location": "src/old_protocol.c:19", "problem": "@satisfies のあとに ID がありません"},
    ]
    assert "missing_paths" not in overview
    assert "note" not in overview


def test_needs_in_code_for_one_file(store: NeedsStore, code_index: CodeIndex) -> None:
    result = query.needs_in_code(store, code_index, path="src/can_frame.c")
    assert result["files"] == ["src/can_frame.c"]
    assert result["tags"] == [{
        "location": "src/can_frame.c:13",
        "tag": "satisfies",
        "needs": [query.summarize(store.needs["SWR_001"]), query.summarize(store.needs["SWR_003"])],
    }]


def test_needs_in_code_for_a_folder(store: NeedsStore, code_index: CodeIndex) -> None:
    result = query.needs_in_code(store, code_index, path="./unittest/")
    assert result["path"] == "unittest"
    assert [tag["location"] for tag in result["tags"]] == ["unittest/test_temp_sensor.c:12"]
    assert len(query.needs_in_code(store, code_index, path=".")["files"]) == 5


def test_needs_in_code_accepts_windows_and_absolute_paths(store: NeedsStore, code_index: CodeIndex) -> None:
    assert query.needs_in_code(store, code_index, path="src\\temp_sensor.h")["files"] == ["src/temp_sensor.h"]
    absolute: str = (SAMPLE_PROJECT / "src" / "temp_sensor.h").as_posix()
    assert query.needs_in_code(store, code_index, path=absolute)["files"] == ["src/temp_sensor.h"]


def test_needs_in_code_shows_problems_per_tag(store: NeedsStore, code_index: CodeIndex) -> None:
    tags = query.needs_in_code(store, code_index, path="src/old_protocol.c")["tags"]
    assert [tag.get("problems") for tag in tags] == [
        None,  # SWR_004 は needs.json にあるので、問題はありません
        ["needs.json にない ID です: SWR_999"],
        ["ID の形になっていません: swr_003（SWR_003 のことかもしれません）"],
        ["@satisfies のあとに ID がありません"],
    ]


def test_needs_in_code_rejects_paths_that_were_not_read(store: NeedsStore, code_index: CodeIndex) -> None:
    with pytest.raises(UnknownNameError, match="近い候補: src/temp_sensor.c"):
        query.needs_in_code(store, code_index, path="src/temp_sensr.c")


def test_needs_in_code_for_a_file_without_tags(store: NeedsStore, tmp_path: Path) -> None:
    (tmp_path / "plain.c").write_text("int counter;\n", encoding="utf-8")
    index = scan_code(CodeConfig(root=tmp_path, paths=(".",)))
    result = query.needs_in_code(store, index, path="plain.c")
    assert result["tags"] == []
    assert "タグがありません" in result["note"]


def test_needs_in_code_notes_when_nothing_was_read(store: NeedsStore, tmp_path: Path) -> None:
    index = scan_code(CodeConfig(root=tmp_path, paths=("src",)))
    overview = query.needs_in_code(store, index)
    assert overview["missing_paths"] == ["src"]
    assert "1 つもありませんでした" in overview["note"]
