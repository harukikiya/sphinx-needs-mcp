"""実際にコマンドとしてサーバーを起動し、stdio（標準入出力）でつないで確かめるテストです。

test_server.py はメモリの中でつなぎますが、こちらは Claude Code と同じように、
別のプロセスとしてサーバーを起動します。次のような失敗は、このテストでしか見つかりません。

- コマンドの入口（``python -m sphinx_needs_mcp``）が壊れている
- 起動時に標準出力へ何か書いてしまい、MCP のやり取りが壊れる
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters
from mcp.client import Client

from .conftest import NEEDS_JSON_FILES, SAMPLE_CONFIG, SAMPLE_UBPROJECT

pytestmark = pytest.mark.anyio


async def test_server_works_over_stdio() -> None:
    # 版ごとの違いは他のテストで確かめているので、ここでは最新の版の fixture だけを使います。
    needs_json: Path = NEEDS_JSON_FILES[-1]
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m", "sphinx_needs_mcp",
            "--needs-json", str(needs_json),
            "--ubproject", str(SAMPLE_UBPROJECT),
            "--config", str(SAMPLE_CONFIG),
        ],
    )
    async with Client(params) as client:
        tools = await client.list_tools()
        result = await client.call_tool("describe_project", {})
        checked = await client.call_tool("check_rules", {})
        impacted = await client.call_tool("impact", {"need_ids": ["SYS_001"]})
        matrix = await client.call_tool("check_matrices", {})

    assert "describe_project" in {tool.name for tool in tools.tools}
    assert not result.is_error
    assert result.structured_content is not None
    assert result.structured_content["project"] == "サンプル温度ノード"
    # 設定ファイルも、コマンドの引数（--config）から読めていることを確かめます。
    assert not checked.is_error
    assert checked.structured_content is not None
    assert checked.structured_content["summary"]["failed"] == 3
    # コードのタグの読み取りも、別のプロセスで動かしたときに同じ結果になることを確かめます。
    assert not impacted.is_error
    assert impacted.structured_content is not None
    assert impacted.structured_content["total"] == 4
    assert {"path": "src/temp_sensor.c", "needs": ["SWR_001"]} in impacted.structured_content["code_files"]
    assert not matrix.is_error
    assert matrix.structured_content is not None
    assert matrix.structured_content["summary"]["holes"] == 3
