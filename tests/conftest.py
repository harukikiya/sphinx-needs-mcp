"""テスト全体で使う「準備」（pytest の fixture）をまとめたファイルです。

pytest は、テスト関数の引数の名前を見て、ここに書いた同じ名前の関数を自動で呼び、
その戻り値を渡してくれます。たとえば ``def test_x(store):`` と書けば、下の
``store()`` が作ったものが引数に入ります。

needs.json の fixture は sphinx-needs の版ごとに用意してあり（例：8.0 と 9.3）、
``needs_json`` を使うテストは、すべての版で 1 回ずつ実行されます。
こうすることで、古い版の needs.json にも対応できているかを毎回確かめられます。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from sphinx_needs_mcp.code import CodeIndex, scan_code
from sphinx_needs_mcp.config import McpConfig, load_config
from sphinx_needs_mcp.store import NeedsStore, load_store

#: fixture を置いているフォルダです。
FIXTURE_DIR: Path = Path(__file__).parent / "fixtures"

#: サンプルプロジェクトのフォルダです（原稿の docs、コードの src と unittest、設定ファイルがあります）。
SAMPLE_PROJECT: Path = FIXTURE_DIR / "sample_project"

#: サンプルプロジェクトの原稿のフォルダです（ubproject.toml もここにあります）。
SAMPLE_DOCS: Path = SAMPLE_PROJECT / "docs"

#: サンプルプロジェクトの ubproject.toml です。
SAMPLE_UBPROJECT: Path = SAMPLE_DOCS / "ubproject.toml"

#: サンプルプロジェクトの設定ファイル（網羅の規則・注目するもの・コードのタグ）です。
SAMPLE_CONFIG: Path = SAMPLE_PROJECT / "sphinx-needs-mcp.toml"

#: 版ごとの needs.json です（scripts/make_fixtures.py が作ります）。
NEEDS_JSON_FILES: list[Path] = sorted(FIXTURE_DIR.glob("needs-sphinx-needs-*.json"))


def _version_label(path: Path) -> str:
    """テスト結果の表示に使う名前（例："sphinx-needs-9.3"）を作ります。"""
    return path.stem.removeprefix("needs-")


@pytest.fixture(params=NEEDS_JSON_FILES, ids=_version_label)
def needs_json(request: pytest.FixtureRequest) -> Path:
    """版ごとの needs.json のパスです。これを使うテストは版の数だけ繰り返されます。"""
    return request.param


@pytest.fixture
def store(needs_json: Path) -> NeedsStore:
    """ubproject.toml の情報も足して読み込んだストアです（いちばんよく使う形です）。"""
    return load_store(needs_json, ubproject=SAMPLE_UBPROJECT, docs_dir=Path("docs"))


@pytest.fixture
def bare_store(needs_json: Path) -> NeedsStore:
    """needs.json だけで読み込んだストアです（ubproject.toml がないプロジェクトの代わり）。"""
    return load_store(needs_json)


@pytest.fixture
def config() -> McpConfig:
    """サンプルプロジェクトの設定ファイルを読み込んだものです。"""
    return load_config(SAMPLE_CONFIG)


@pytest.fixture
def code_index(config: McpConfig) -> CodeIndex:
    """サンプルプロジェクトのコード（src と unittest）から集めた、タグの索引です。"""
    assert config.code is not None
    return scan_code(config.code)


@pytest.fixture
def anyio_backend() -> str:
    """非同期のテストを asyncio で動かします（指定しないと trio でも動かそうとします）。"""
    return "asyncio"
