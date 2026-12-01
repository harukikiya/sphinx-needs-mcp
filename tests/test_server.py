"""server.py のテストです。MCP のやり取りを通して、ツールを呼んで確かめます。

``Client`` にサーバーのオブジェクトをそのまま渡すと、別のプロセスを起動せずに、
メモリの中で MCP の接続ができます。Claude Code と同じ流れ（ツールの一覧を取る →
ツールを呼ぶ）を、JSON-RPC のやり取りも含めて確かめられます。
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from mcp.client import Client

from sphinx_needs_mcp.server import build_server, resolve_config_path

from .conftest import SAMPLE_CONFIG, SAMPLE_DOCS, SAMPLE_UBPROJECT

# このファイルのテストは、すべて非同期（async）で動かします。
pytestmark = pytest.mark.anyio

TOOL_NAMES = {
    "describe_project",
    "get_need",
    "search_needs",
    "trace",
    "impact",
    "status_report",
    "check_rules",
    "check_matrices",
    "needs_in_code",
}


async def test_nine_read_only_tools_are_listed(needs_json: Path) -> None:
    async with Client(build_server(needs_json)) as client:
        result = await client.list_tools()
    assert {tool.name for tool in result.tools} == TOOL_NAMES
    # すべて読み取り専用の注釈が付いていることを確かめます。
    assert all(tool.annotations and tool.annotations.read_only_hint for tool in result.tools)


async def test_parameters_have_descriptions(needs_json: Path) -> None:
    """引数の説明は、AI が正しく呼ぶための手がかりなので、ちゃんと届いているかを確かめます。"""
    async with Client(build_server(needs_json)) as client:
        result = await client.list_tools()
    search = next(tool for tool in result.tools if tool.name == "search_needs")
    properties = search.input_schema["properties"]
    assert "describe_project" in properties["need_type"]["description"]
    assert properties["limit"]["maximum"] == 500


async def test_get_need_returns_structured_content(needs_json: Path) -> None:
    server = build_server(needs_json, ubproject=SAMPLE_UBPROJECT, docs_dir=Path("docs"))
    async with Client(server) as client:
        result = await client.call_tool("get_need", {"need_id": "SWR_001"})
    assert not result.is_error
    assert result.structured_content is not None
    assert result.structured_content["links"]["incoming"] == {"verifies": ["SWV_001", "SWV_002"]}


async def test_unknown_id_reaches_the_model_as_a_message(needs_json: Path) -> None:
    """想定内の失敗は、理由が AI に読めるエラーとして返ります。"""
    async with Client(build_server(needs_json)) as client:
        result = await client.call_tool("get_need", {"need_id": "SWR_005"})
    assert result.is_error
    assert "近い ID" in result.content[0].text


async def test_unknown_type_lists_available_types(needs_json: Path) -> None:
    async with Client(build_server(needs_json)) as client:
        result = await client.call_tool("search_needs", {"need_type": "swr"})
    assert result.is_error
    assert "swverif" in result.content[0].text


async def test_out_of_range_limit_is_rejected_before_running(needs_json: Path) -> None:
    """引数の範囲（1〜500）は、ツールが動く前に MCP の側で確かめられます。"""
    async with Client(build_server(needs_json)) as client:
        result = await client.call_tool("search_needs", {"limit": 0})
    assert result.is_error


async def test_missing_needs_json_explains_how_to_build(tmp_path: Path) -> None:
    async with Client(build_server(tmp_path / "needs.json")) as client:
        result = await client.call_tool("status_report", {})
    assert result.is_error
    assert "needs_build_json" in result.content[0].text


async def test_stale_needs_json_adds_a_warning(tmp_path: Path, needs_json: Path) -> None:
    """原稿が needs.json より新しいと、結果に warning が付きます。"""
    docs = tmp_path / "docs"
    shutil.copytree(SAMPLE_DOCS, docs)
    built = tmp_path / "needs.json"
    shutil.copy(needs_json, built)
    old = built.stat().st_mtime - 100
    for path in docs.rglob("*"):
        os.utime(path, (old, old))
    newer = built.stat().st_mtime + 100
    os.utime(docs / "system.md", (newer, newer))

    async with Client(build_server(built, docs_dir=docs)) as client:
        result = await client.call_tool("status_report", {})
    assert result.structured_content is not None
    assert "system.md" in result.structured_content["warning"]


# -----------------------------------------------------------------------------
# 設定ファイル（網羅の規則と注目するもの）
# -----------------------------------------------------------------------------

def server_with_config(needs_json: Path, config_path: Path | None = SAMPLE_CONFIG):
    """サンプルの ubproject.toml と設定ファイルを使うサーバーを作ります。"""
    return build_server(needs_json, ubproject=SAMPLE_UBPROJECT, config_path=config_path)


async def test_check_rules_returns_violations(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json)) as client:
        result = await client.call_tool("check_rules", {})
    assert not result.is_error
    assert result.structured_content is not None
    assert result.structured_content["summary"]["failed"] == 3


async def test_check_rules_can_check_one_rule(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json)) as client:
        result = await client.call_tool("check_rules", {"rule_id": "sysreq-is-refined"})
    assert result.structured_content is not None
    only = result.structured_content["rules"]
    assert [rule["id"] for rule in only] == ["sysreq-is-refined"]
    assert only[0]["violations"][0]["id"] == "SYS_003"


async def test_check_rules_without_config_explains_what_to_do(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json, config_path=None)) as client:
        result = await client.call_tool("check_rules", {})
    assert result.is_error
    assert "sphinx-needs-mcp.toml" in result.content[0].text


async def test_broken_config_reaches_the_model_as_a_message(tmp_path: Path, needs_json: Path) -> None:
    broken = tmp_path / "sphinx-needs-mcp.toml"
    broken.write_text(
        '[[rules]]\nid = "a"\nrequire = { incoming = "verifies", field = "x" }\n', encoding="utf-8",
    )
    async with Client(server_with_config(needs_json, config_path=broken)) as client:
        result = await client.call_tool("check_rules", {})
    assert result.is_error
    assert "どれか 1 つだけ" in result.content[0].text


async def test_explicit_missing_config_is_not_ignored(tmp_path: Path, needs_json: Path) -> None:
    """--config で指定したファイルがないときは、黙って無視せずに知らせます。"""
    async with Client(server_with_config(needs_json, config_path=tmp_path / "none.toml")) as client:
        result = await client.call_tool("status_report", {})
    assert result.is_error
    assert "設定ファイルが見つかりません" in result.content[0].text


async def test_status_report_includes_watch(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json)) as client:
        result = await client.call_tool("status_report", {})
    assert result.structured_content is not None
    assert [item["id"] for item in result.structured_content["watched"]["tbd_items"]] == ["SWR_003"]
    assert result.structured_content["breakdowns"][0]["field"] == "environment"


async def test_status_report_without_config_has_no_watch(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json, config_path=None)) as client:
        result = await client.call_tool("status_report", {})
    assert result.structured_content is not None
    assert "watched" not in result.structured_content


async def test_describe_project_lists_rules(needs_json: Path) -> None:
    """AI が check_rules を使えると気づけるように、describe_project で規則の一覧を見せます。"""
    async with Client(server_with_config(needs_json)) as client:
        result = await client.call_tool("describe_project", {})
    assert result.structured_content is not None
    assert result.structured_content["rules"][0]["id"] == "swreq-is-verified"
    # コードのタグを読む設定があることも見せます（needs_in_code を使えると気づけるように）。
    assert result.structured_content["code"] == {
        "paths": ["src", "unittest"], "tags": ["satisfies", "verifies"],
    }
    # 観点マトリクスの一覧も見せます（check_matrices を使えると気づけるように）。
    assert [item["id"] for item in result.structured_content["matrices"]] == ["swreq-x-environment"]


# -----------------------------------------------------------------------------
# 観点マトリクス
# -----------------------------------------------------------------------------

async def test_check_matrices_returns_holes(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json)) as client:
        result = await client.call_tool("check_matrices", {"grid": True})
    assert not result.is_error
    assert result.structured_content is not None
    matrix = result.structured_content["matrices"][0]
    assert matrix["holes"] == {"SWR_002": ["host", "target"], "SWR_003": ["target"]}
    assert matrix["grid"]["SWR_001"]["target"] == ["SWV_001"]


async def test_check_matrices_unknown_id_reaches_the_model_as_a_message(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json)) as client:
        result = await client.call_tool("check_matrices", {"matrix_id": "swreq-x-env"})
    assert result.is_error
    assert "近い候補: swreq-x-environment" in result.content[0].text


async def test_check_matrices_without_config_explains_what_to_do(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json, config_path=None)) as client:
        result = await client.call_tool("check_matrices", {})
    assert result.is_error
    assert "観点マトリクスを書いた設定ファイルがありません" in result.content[0].text


# -----------------------------------------------------------------------------
# 影響範囲とコードからの逆引き
# -----------------------------------------------------------------------------

async def test_get_need_includes_code_locations(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json)) as client:
        result = await client.call_tool("get_need", {"need_id": "SWR_003"})
    assert result.structured_content is not None
    assert result.structured_content["code"] == {"satisfies": ["src/can_frame.c:13"]}


async def test_impact_returns_needs_and_code_files(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json)) as client:
        result = await client.call_tool("impact", {"need_ids": ["SYS_002"]})
    assert not result.is_error
    assert result.structured_content is not None
    assert [item["id"] for item in result.structured_content["impacted"]] == ["SWR_003", "SWR_004", "SWV_002"]
    assert [item["path"] for item in result.structured_content["code_files"]] == [
        "src/can_frame.c", "src/old_protocol.c",
    ]


async def test_impact_without_config_has_no_code_files(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json, config_path=None)) as client:
        result = await client.call_tool("impact", {"need_ids": ["SYS_002"]})
    assert result.structured_content is not None
    assert "code_files" not in result.structured_content


async def test_impact_needs_at_least_one_id(needs_json: Path) -> None:
    async with Client(build_server(needs_json)) as client:
        result = await client.call_tool("impact", {"need_ids": []})
    assert result.is_error


async def test_needs_in_code_overview_and_one_file(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json)) as client:
        overview = await client.call_tool("needs_in_code", {})
        one_file = await client.call_tool("needs_in_code", {"path": "src/temp_sensor.h"})
    assert overview.structured_content is not None
    assert overview.structured_content["tags"] == 8
    assert len(overview.structured_content["problems"]) == 3
    assert one_file.structured_content is not None
    assert one_file.structured_content["tags"][0]["needs"][0]["id"] == "SWR_001"


async def test_needs_in_code_unknown_path_reaches_the_model_as_a_message(needs_json: Path) -> None:
    async with Client(server_with_config(needs_json)) as client:
        result = await client.call_tool("needs_in_code", {"path": "src/temp_sensr.c"})
    assert result.is_error
    assert "近い候補: src/temp_sensor.c" in result.content[0].text


async def test_needs_in_code_without_code_settings_explains_what_to_do(
    tmp_path: Path, needs_json: Path,
) -> None:
    no_code = tmp_path / "sphinx-needs-mcp.toml"
    no_code.write_text('[watch]\nfields = ["tbd_items"]\n', encoding="utf-8")
    for config_path in (None, no_code):
        async with Client(server_with_config(needs_json, config_path=config_path)) as client:
            result = await client.call_tool("needs_in_code", {})
        assert result.is_error
        assert "[code]" in result.content[0].text


# -----------------------------------------------------------------------------
# 設定ファイルの選び方（コマンドの引数）
# -----------------------------------------------------------------------------

def test_explicit_config_is_used_even_if_missing(tmp_path: Path) -> None:
    explicit = tmp_path / "none.toml"
    assert resolve_config_path(explicit, default=tmp_path / "sphinx-needs-mcp.toml") == explicit


def test_default_config_is_used_when_present(tmp_path: Path) -> None:
    default = tmp_path / "sphinx-needs-mcp.toml"
    default.write_text("", encoding="utf-8")
    assert resolve_config_path(None, default=default) == default


def test_no_config_when_default_is_absent(tmp_path: Path) -> None:
    assert resolve_config_path(None, default=tmp_path / "sphinx-needs-mcp.toml") is None
