"""rules.py のテストです。網羅の規則の結果と、[watch] のまとめ方を確かめます。

サンプルプロジェクトでは、わざと次の 3 つが規則を守れていません。

- SWR_002：承認済みなのに、どの検証ケースからも参照されていない
- SYS_003：どのソフトウェア要件にも詳細化されていない
- SWR_002：承認済みなのに、コードの @satisfies から参照されていない（実装されていない）
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from sphinx_needs_mcp import rules
from sphinx_needs_mcp.code import CodeIndex
from sphinx_needs_mcp.config import ConfigError, McpConfig, load_config
from sphinx_needs_mcp.schema import LinkType, NeedType, ProjectSchema, UnknownNameError
from sphinx_needs_mcp.store import NeedsStore

from .conftest import SAMPLE_PROJECT


def make_config(tmp_path: Path, text: str) -> McpConfig:
    """一時フォルダに設定ファイルを書いて読み込みます（その場で規則を作って試すため）。"""
    path = tmp_path / "sphinx-needs-mcp.toml"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


def result_of(report: dict[str, Any], rule_id: str) -> dict[str, Any]:
    """check_rules の結果から、規則 1 つ分の結果を取り出します。"""
    return next(result for result in report["rules"] if result["id"] == rule_id)


def violation_ids(result: dict[str, Any]) -> list[str]:
    return [violation["id"] for violation in result["violations"]]


# -----------------------------------------------------------------------------
# サンプルの設定ファイル
# -----------------------------------------------------------------------------

def test_sample_rules_find_the_gaps(store: NeedsStore, config: McpConfig) -> None:
    report = rules.check_rules(store, config)
    assert report["summary"] == {"rules": 6, "passed": 3, "failed": 3, "violations": 3}

    verified = result_of(report, "swreq-is-verified")
    assert verified["checked"] == 3  # obsolete の SWR_004 は対象から外れます
    assert violation_ids(verified) == ["SWR_002"]
    assert verified["violations"][0]["reason"] == (
        "swverif からの verifies で参照されていません（1 件以上必要です）"
    )

    refined = result_of(report, "sysreq-is-refined")
    assert violation_ids(refined) == ["SYS_003"]

    # コードの条件：承認済みの SWR_001 と SWR_002 のうち、コードにタグがあるのは SWR_001 だけです。
    implemented = result_of(report, "approved-swreq-is-implemented")
    assert implemented["checked"] == 2
    assert violation_ids(implemented) == ["SWR_002"]
    assert implemented["violations"][0]["reason"] == (
        "コードの @satisfies で参照されていません（1 か所以上必要です）"
    )


def test_rules_reproduce_the_reference_report(store: NeedsStore, config: McpConfig) -> None:
    """参照（rp2040-temp-monitor）の status_report にあった集計を、規則と [watch] で出せることを確かめます。

    下の ``expected_*`` は、参照の実装と同じ計算をここで書き直したものです。
    規則で出した結果が、これと一致すれば「置き換えられる」と言えます。
    """
    ordered = [store.needs[k] for k in sorted(store.needs)]
    expected_without_verification = [
        n["id"] for n in ordered
        if n["type"] == "swreq" and n.get("status") != "obsolete" and not n.get("verifies_back")
    ]
    expected_tbd = {n["id"]: n["tbd_items"] for n in ordered if n.get("tbd_items")}
    expected_open = [n["id"] for n in ordered if n.get("open_params")]
    expected_env = dict(Counter(
        n.get("environment") or "unset" for n in ordered if n["type"] == "swverif"
    ))

    report = rules.check_rules(store, config, rule_id="swreq-is-verified")
    watch = rules.watch_report(store, config)

    assert violation_ids(report["rules"][0]) == expected_without_verification
    assert {item["id"]: item["value"] for item in watch["watched"]["tbd_items"]} == expected_tbd
    assert [item["id"] for item in watch["watched"]["open_params"]] == expected_open
    assert watch["breakdowns"][0]["counts"] == expected_env


# -----------------------------------------------------------------------------
# 規則のいろいろな書き方
# -----------------------------------------------------------------------------

def test_only_one_rule_can_be_checked(store: NeedsStore, config: McpConfig) -> None:
    report = rules.check_rules(store, config, rule_id="sysreq-is-refined")
    assert [result["id"] for result in report["rules"]] == ["sysreq-is-refined"]


def test_unknown_rule_id_suggests_close_ones(store: NeedsStore, config: McpConfig) -> None:
    with pytest.raises(UnknownNameError, match="近い候補: sysreq-is-refined"):
        rules.check_rules(store, config, rule_id="sysreq-refined")


def test_minimum_count_of_links(store: NeedsStore, tmp_path: Path) -> None:
    """min を 2 にすると、検証ケースが 1 件しかない要件が違反になります。"""
    config = make_config(tmp_path, (
        '[[rules]]\nid = "twice"\n'
        'select = { type = "swreq", status = ["draft", "approved"] }\n'
        'require = { incoming = "verifies", min = 2 }\n'
    ))
    result = rules.check_rules(store, config)["rules"][0]
    reasons = {v["id"]: v["reason"] for v in result["violations"]}
    assert "SWR_001" not in reasons  # SWV_001 と SWV_002 の 2 件から参照されています
    assert reasons["SWR_003"] == "verifies で参照されているのが 1 件だけです（2 件以上必要です）"
    assert reasons["SWR_002"] == "verifies で参照されていません（2 件以上必要です）"


def test_outgoing_link_with_partner_type(store: NeedsStore, tmp_path: Path) -> None:
    """linked_type で相手の型を限ると、型の違う相手へのリンクは数えません。"""
    config = make_config(tmp_path, (
        '[[rules]]\nid = "verifies-sysreq"\n'
        'select = { type = "swverif" }\n'
        'require = { outgoing = "verifies", linked_type = "sysreq" }\n'
    ))
    result = rules.check_rules(store, config)["rules"][0]
    assert violation_ids(result) == ["SWV_001", "SWV_002"]
    assert result["violations"][0]["reason"] == (
        "sysreq への verifies のリンクがありません（1 件以上必要です）"
    )


def test_select_by_field_value(store: NeedsStore, tmp_path: Path) -> None:
    config = make_config(tmp_path, (
        '[[rules]]\nid = "service"\n'
        'select = { where = { layer = "service" } }\n'
        'require = { field = "layer" }\n'
    ))
    assert rules.check_rules(store, config)["rules"][0]["checked"] == 3


def test_field_must_have_a_value(store: NeedsStore, tmp_path: Path) -> None:
    config = make_config(tmp_path, (
        '[[rules]]\nid = "layer"\nselect = { type = "swverif" }\nrequire = { field = "layer" }\n'
    ))
    result = rules.check_rules(store, config)["rules"][0]
    assert {v["reason"] for v in result["violations"]} == {"layer に値が入っていません"}


def test_field_must_be_empty(store: NeedsStore, tmp_path: Path) -> None:
    config = make_config(tmp_path, (
        '[[rules]]\nid = "no-tbd"\nselect = { type = "swreq" }\n'
        'require = { field = "tbd_items", empty = true }\n'
    ))
    result = rules.check_rules(store, config)["rules"][0]
    assert violation_ids(result) == ["SWR_003"]
    assert result["violations"][0]["reason"].startswith("tbd_items に値が残っています: TBD-002")


def test_violations_are_capped_by_limit(store: NeedsStore, tmp_path: Path) -> None:
    config = make_config(tmp_path, (
        '[[rules]]\nid = "all"\nrequire = { field = "layer" }\n'
    ))
    result = rules.check_rules(store, config, limit=1)["rules"][0]
    assert result["violation_count"] == 5  # SYS の 3 件と SWV の 2 件に layer がありません
    assert len(result["violations"]) == 1
    assert result["truncated"] is True


# -----------------------------------------------------------------------------
# 名前の誤りと、0 件のときの知らせ
# -----------------------------------------------------------------------------

def test_unknown_link_in_rule_names_the_rule(store: NeedsStore, tmp_path: Path) -> None:
    """規則の中の名前を間違えたときは、どの規則の誤りかが分かるようにします。"""
    config = make_config(tmp_path, (
        '[[rules]]\nid = "typo"\nrequire = { incoming = "verify" }\n'
    ))
    with pytest.raises(UnknownNameError, match="規則「typo」のリンク「verify」") as info:
        rules.check_rules(store, config)
    assert "近い候補: verifies" in str(info.value)


def test_unknown_status_is_caught_when_enum_is_known(store: NeedsStore, tmp_path: Path) -> None:
    config = make_config(tmp_path, (
        '[[rules]]\nid = "typo"\nselect = { status = "aproved" }\nrequire = { field = "layer" }\n'
    ))
    with pytest.raises(UnknownNameError, match="近い候補: approved"):
        rules.check_rules(store, config)


def test_zero_selected_needs_comes_with_a_note(bare_store: NeedsStore, tmp_path: Path) -> None:
    """列挙値が分からず綴りを確かめられないときでも、対象 0 件なら注意を添えます。"""
    config = make_config(tmp_path, (
        '[[rules]]\nid = "typo"\nselect = { status = "aproved" }\nrequire = { field = "layer" }\n'
    ))
    result = rules.check_rules(bare_store, config)["rules"][0]
    assert result["checked"] == 0
    assert result["passed"] is True
    assert "対象の need が 0 件" in result["note"]


def test_links_to_missing_needs_are_not_counted(tmp_path: Path) -> None:
    """リンク先が存在しない（dead link）リンクは、つながっているとは数えません。"""
    store = NeedsStore(
        needs={"A": {"id": "A", "type": "req", "title": "A", "refines": ["GONE"]}},
        schema=ProjectSchema(
            types={"req": NeedType("req", "要件")},
            links={"refines": LinkType("refines", "refines", "refined by")},
            fields={},
        ),
    )
    config = make_config(tmp_path, '[[rules]]\nid = "parent"\nrequire = { outgoing = "refines" }\n')
    assert violation_ids(rules.check_rules(store, config)["rules"][0]) == ["A"]


# -----------------------------------------------------------------------------
# コードの条件
# -----------------------------------------------------------------------------

def code_rule_config(tmp_path: Path, require: str) -> McpConfig:
    """サンプルのコードを読む [code] と、コードの条件の規則を 1 つ持つ設定を作ります。"""
    # 設定ファイルを一時フォルダに置くので、サンプルのコードのフォルダは絶対パスで書きます。
    src: str = (SAMPLE_PROJECT / "src").as_posix()
    unittest: str = (SAMPLE_PROJECT / "unittest").as_posix()
    return make_config(tmp_path, (
        f'[[rules]]\nid = "code"\nselect = {{ type = "swreq", status = "approved" }}\nrequire = {require}\n'
        f'[code]\npaths = ["{src}", "{unittest}"]\ntags = ["satisfies", "verifies"]\n'
    ))


def test_minimum_count_of_code_tags(store: NeedsStore, tmp_path: Path) -> None:
    """SWR_001 の @satisfies は 3 か所（can_frame.c・temp_sensor.c・temp_sensor.h）です。"""
    enough = rules.check_rules(store, code_rule_config(tmp_path, '{ code = "satisfies", min = 3 }'))
    assert violation_ids(enough["rules"][0]) == ["SWR_002"]

    (tmp_path / "more").mkdir()
    too_many = rules.check_rules(
        store, code_rule_config(tmp_path / "more", '{ code = "satisfies", min = 4 }'),
    )
    result = too_many["rules"][0]
    assert violation_ids(result) == ["SWR_001", "SWR_002"]
    assert result["violations"][0]["reason"] == (
        "コードの @satisfies で参照されているのが 3 か所だけです（4 か所以上必要です）"
    )


def test_code_tags_are_counted_per_tag_name(store: NeedsStore, tmp_path: Path) -> None:
    """@verifies（テストのコード）は、@satisfies とは別に数えます。"""
    report = rules.check_rules(store, code_rule_config(tmp_path, '{ code = "verifies" }'))
    assert violation_ids(report["rules"][0]) == ["SWR_002"]
    assert report["rules"][0]["violations"][0]["reason"].startswith("コードの @verifies で")


def test_given_code_index_is_used(store: NeedsStore, config: McpConfig) -> None:
    """索引を渡せば、コードを読み直さずにそれを使います（タグがない索引なら、どれも違反です）。"""
    assert config.code is not None
    empty = CodeIndex(config=config.code)
    report = rules.check_rules(store, config, rule_id="approved-swreq-is-implemented", code=empty)
    assert violation_ids(report["rules"][0]) == ["SWR_001", "SWR_002"]


def test_code_rule_needs_code_settings(store: NeedsStore, config: McpConfig) -> None:
    """設定ファイルを読まずに組み立てた設定で [code] がなければ、分かりやすいエラーにします。"""
    without_code = McpConfig(path=config.path, rules=config.rules)
    with pytest.raises(ConfigError, match=r"\[code\] がありません"):
        rules.check_rules(store, without_code)


# -----------------------------------------------------------------------------
# any_of（どれか 1 つを満たせばよい）
# -----------------------------------------------------------------------------

def test_any_of_passes_when_one_option_holds(store: NeedsStore, tmp_path: Path) -> None:
    """SWR_002 は検証ケースがありませんが、open_params（決めきれていない値）があるので、よしとします。"""
    config = make_config(tmp_path, (
        '[[rules]]\nid = "verified-or-open"\nselect = { type = "swreq", status = "approved" }\n'
        'require = { any_of = [\n'
        '    { incoming = "verifies", linked_type = "swverif" },\n'
        '    { field = "open_params" },\n'
        ']}\n'
    ))
    result = rules.check_rules(store, config)["rules"][0]
    assert (result["checked"], result["passed"]) == (2, True)


def test_any_of_lists_every_reason_when_none_holds(store: NeedsStore, tmp_path: Path) -> None:
    config = make_config(tmp_path, (
        '[[rules]]\nid = "verified-or-tbd"\nselect = { type = "swreq", status = "approved" }\n'
        'require = { any_of = [\n'
        '    { incoming = "verifies", linked_type = "swverif" },\n'
        '    { field = "tbd_items" },\n'
        ']}\n'
    ))
    result = rules.check_rules(store, config)["rules"][0]
    assert violation_ids(result) == ["SWR_002"]
    assert result["violations"][0]["reason"] == (
        "どれも満たしていません: swverif からの verifies で参照されていません（1 件以上必要です）。"
        "tbd_items に値が入っていません"
    )


def test_any_of_names_are_checked(store: NeedsStore, tmp_path: Path) -> None:
    config = make_config(tmp_path, (
        '[[rules]]\nid = "typo"\nrequire = { any_of = [{ field = "tbd_items" }, { incoming = "verify" }] }\n'
    ))
    with pytest.raises(UnknownNameError, match="規則「typo」のリンク「verify」"):
        rules.check_rules(store, config)


def test_any_of_with_code_reads_the_code(store: NeedsStore, tmp_path: Path) -> None:
    """any_of の中にコードの条件があれば、コードを読んでから調べます（SWR_001 は @satisfies があります）。"""
    report = rules.check_rules(
        store, code_rule_config(tmp_path, '{ any_of = [{ field = "tbd_items" }, { code = "satisfies" }] }'),
    )
    assert violation_ids(report["rules"][0]) == ["SWR_002"]


# -----------------------------------------------------------------------------
# [watch]
# -----------------------------------------------------------------------------

def test_watch_report_lists_values_and_breakdowns(store: NeedsStore, config: McpConfig) -> None:
    watch = rules.watch_report(store, config)
    assert [item["id"] for item in watch["watched"]["tbd_items"]] == ["SWR_003"]
    assert watch["watched"]["open_params"][0]["value"].startswith("TBD-001")
    assert watch["breakdowns"] == [
        {"type": "swverif", "field": "environment", "counts": {"host": 1, "target": 1}},
    ]


def test_watch_report_is_empty_without_watch(store: NeedsStore, tmp_path: Path) -> None:
    config = make_config(tmp_path, '[[rules]]\nid = "r"\nrequire = { field = "layer" }\n')
    assert rules.watch_report(store, config) == {}


def test_unknown_watch_field_is_reported(store: NeedsStore, tmp_path: Path) -> None:
    config = make_config(tmp_path, '[watch]\nfields = ["tbd"]\n')
    with pytest.raises(UnknownNameError, match="近い候補: tbd_items"):
        rules.watch_report(store, config)


def test_rule_list_for_describe_project(config: McpConfig) -> None:
    listed = rules.rule_list(config)
    assert listed[0] == {
        "id": "swreq-is-verified",
        "description": "廃止していないソフトウェア要件は、検証ケースから参照されていること",
    }


def test_unknown_rule_id_says_it_is_not_in_the_config(store: NeedsStore, config: McpConfig) -> None:
    """規則の id は設定ファイルに書くものなので、「設定ファイルにありません」と知らせます。"""
    with pytest.raises(UnknownNameError, match="規則「nothing」は設定ファイルにありません"):
        rules.check_rules(store, config, rule_id="nothing")
