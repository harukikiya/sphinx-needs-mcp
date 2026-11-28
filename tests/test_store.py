"""store.py のテストです。needs.json の読み込みと、鮮度の確認を確かめます。"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from sphinx_needs_mcp.store import NeedsJsonError, NeedsStore, find_newer_sources, load_store, source_of

from .conftest import NEEDS_JSON_FILES, SAMPLE_DOCS


def test_fixtures_exist() -> None:
    """fixture が 1 つもないと、版ごとのテストが黙ってすべて飛ばされてしまうので確かめます。"""
    labels = {path.name for path in NEEDS_JSON_FILES}
    assert "needs-sphinx-needs-8.0.json" in labels  # rp2040-temp-monitor で使っている版
    assert "needs-sphinx-needs-9.3.json" in labels  # いま固定している最新の版


def test_current_version_is_loaded(store: NeedsStore) -> None:
    """版を設定していないプロジェクトでは、版の名前が空文字の版を読みます。"""
    assert len(store.needs) == 9
    assert store.project == "サンプル温度ノード"
    assert store.built_at == "2026-01-01T00:00:00"  # make_fixtures.py が固定した値です
    assert store.generator.startswith("sphinx_needs ")


def test_missing_needs_json_tells_how_to_make_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="needs_build_json"):
        load_store(tmp_path / "needs.json")


def test_broken_json_is_reported_clearly(tmp_path: Path) -> None:
    broken = tmp_path / "needs.json"
    broken.write_text("{ not json", encoding="utf-8")
    with pytest.raises(NeedsJsonError, match="JSON として読めませんでした"):
        load_store(broken)


def test_json_without_versions_is_reported_clearly(tmp_path: Path) -> None:
    other = tmp_path / "needs.json"
    other.write_text('{"hello": "world"}', encoding="utf-8")
    with pytest.raises(NeedsJsonError, match="versions が見つかりません"):
        load_store(other)


def test_source_shows_file_and_line(store: NeedsStore) -> None:
    """原稿の場所は「docs_dir/ファイル名.拡張子:行」で表します。"""
    source = source_of(store, store.needs["SWR_001"])
    assert source is not None
    assert source.startswith("docs/software.md:")


def test_source_without_docs_dir(bare_store: NeedsStore) -> None:
    source = source_of(bare_store, bare_store.needs["SWR_001"])
    assert source is not None
    assert source.startswith("software.md:")


# -----------------------------------------------------------------------------
# 鮮度の確認
# -----------------------------------------------------------------------------

@pytest.fixture
def copied_docs(tmp_path: Path, needs_json: Path) -> tuple[Path, Path]:
    """原稿と needs.json を一時フォルダに写し、更新日時を自由に変えられるようにします。

    Returns:
        （原稿のフォルダ, needs.json）の組です。
    """
    docs = tmp_path / "docs"
    shutil.copytree(SAMPLE_DOCS, docs)
    built = tmp_path / "needs.json"
    shutil.copy(needs_json, built)
    # まず「原稿はすべて needs.json より古い」状態にそろえます。
    old = built.stat().st_mtime - 100
    for path in docs.rglob("*"):
        os.utime(path, (old, old))
    return docs, built


def test_fresh_when_no_source_is_newer(copied_docs: tuple[Path, Path]) -> None:
    docs, built = copied_docs
    assert find_newer_sources(built, docs) == ()


def test_newer_source_is_reported(copied_docs: tuple[Path, Path]) -> None:
    """原稿を needs.json より後に直すと、そのファイルが報告されます。"""
    docs, built = copied_docs
    newer = built.stat().st_mtime + 100
    os.utime(docs / "software.md", (newer, newer))
    assert find_newer_sources(built, docs) == ("software.md",)
    assert load_store(built, docs_dir=docs).stale_sources == ("software.md",)


def test_build_output_is_not_treated_as_source(copied_docs: tuple[Path, Path]) -> None:
    """_build の中のファイル（ビルドの出力）は、新しくても原稿とはみなしません。"""
    docs, built = copied_docs
    output = docs / "_build" / "html" / "_sources" / "software.md"
    output.parent.mkdir(parents=True)
    output.write_text("ビルドの出力", encoding="utf-8")
    newer = built.stat().st_mtime + 100
    os.utime(output, (newer, newer))
    assert find_newer_sources(built, docs) == ()


def test_missing_docs_dir_is_ignored(tmp_path: Path, needs_json: Path) -> None:
    assert find_newer_sources(needs_json, tmp_path / "no-such-dir") == ()
