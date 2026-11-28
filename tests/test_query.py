"""query.py のテストです。取得・検索・トレース・集計の結果を確かめます。

サンプルプロジェクトのつながりは次のとおりです（矢印はリンクの向き）::

    SYS_001 ← refines ─ SWR_001 ← verifies ─ SWV_001
                     └─ SWR_002                 SWV_002（SWR_001 と SWR_003 を verifies）
    SYS_002 ← refines ─ SWR_003
                     └─ SWR_004（obsolete）
    SYS_003（派生する要件なし）

わざと「検証ケースのない SWR_002」と「派生要件のない SYS_003」を入れてあります。
"""
from __future__ import annotations

from typing import Any

import pytest

from sphinx_needs_mcp import query
from sphinx_needs_mcp.query import NeedNotFoundError
from sphinx_needs_mcp.schema import LinkType, NeedType, ProjectSchema, UnknownNameError
from sphinx_needs_mcp.store import NeedsStore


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
