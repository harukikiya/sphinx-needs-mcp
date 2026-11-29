"""schema.py のテストです。スキーマ（型・リンク・フィールド）を正しく読み取れるかを確かめます。"""
from __future__ import annotations

from pathlib import Path

import pytest

from sphinx_needs_mcp.schema import (
    ProjectSchema,
    SchemaError,
    UnknownNameError,
    merge_ubproject,
    require_name,
    schema_from_needs_json,
)
from sphinx_needs_mcp.store import NeedsStore

# -----------------------------------------------------------------------------
# needs.json だけで読み取れること
# -----------------------------------------------------------------------------

def test_types_come_from_the_needs_themselves(bare_store: NeedsStore) -> None:
    """型は need の type から集め、表示名は type_name を使います。"""
    types = bare_store.schema.types
    assert set(types) == {"sysreq", "swreq", "swverif"}
    assert types["swreq"].title == "ソフトウェア要件"
    assert types["swreq"].prefix is None  # 接頭辞は ubproject.toml がないと分かりません


def test_links_are_found_by_field_type(bare_store: NeedsStore) -> None:
    """field_type が links のものがリンクです。組み込みのリンクには印が付きます。"""
    links = bare_store.schema.links
    assert {"refines", "verifies"} <= set(links)
    assert links["refines"].back_field == "refines_back"
    assert links["links"].builtin is True
    assert links["refines"].builtin is False


def test_builtin_extra_fields_are_left_out(bare_store: NeedsStore) -> None:
    """sphinx-needs が自分で足すフィールド（avatar など）は含めず、利用者のものだけを残します。"""
    assert set(bare_store.schema.fields) == {
        "status", "layer", "tbd_items", "open_params", "method", "environment",
    }


def test_old_needs_json_without_schema_still_finds_links() -> None:
    """needs_schema がない古い形でも、xxx と xxx_back の組からリンクを推測できます。"""
    version_data = {
        "needs": {
            "A": {"id": "A", "type": "req", "refines": ["B"], "refines_back": []},
            "B": {"id": "B", "type": "req", "refines": [], "refines_back": ["A"]},
        },
    }
    schema = schema_from_needs_json(version_data)
    assert set(schema.links) == {"refines"}
    assert schema.fields == {}


# -----------------------------------------------------------------------------
# ubproject.toml で補えること
# -----------------------------------------------------------------------------

def test_ubproject_adds_prefix_enum_and_link_names(store: NeedsStore) -> None:
    schema = store.schema
    assert schema.types["swreq"].prefix == "SWR_"
    assert schema.fields["status"].enum == ("draft", "approved", "obsolete")
    assert schema.fields["layer"].enum == ("application", "service", "driver", "hal")
    assert schema.links["verifies"].incoming == "verified by"
    assert schema.sources == ("needs.json", "ubproject.toml")


def test_old_style_toml_is_also_understood(tmp_path: Path) -> None:
    """古い書き方（extra_options と extra_links）の TOML も読めます。"""
    toml = tmp_path / "ubproject.toml"
    toml.write_text(
        "[needs]\n"
        'extra_options = ["layer", { name = "owner", description = "担当者" }]\n'
        'extra_links = [{ option = "tests", incoming = "tested by", outgoing = "tests" }]\n',
        encoding="utf-8",
    )
    merged = merge_ubproject(ProjectSchema(types={}, links={}, fields={}), toml)
    assert merged.fields["owner"].description == "担当者"
    assert "layer" in merged.fields
    assert merged.links["tests"].incoming == "tested by"


def test_merging_does_not_change_the_original(store: NeedsStore, bare_store: NeedsStore) -> None:
    """補った結果は新しいスキーマとして返し、元のスキーマは書き換えません。"""
    assert bare_store.schema.fields["status"].enum is None
    assert store.schema.fields["status"].enum is not None


def test_broken_toml_is_reported_clearly(tmp_path: Path) -> None:
    toml = tmp_path / "ubproject.toml"
    toml.write_text("[needs\n", encoding="utf-8")
    with pytest.raises(SchemaError, match="TOML として読めませんでした"):
        merge_ubproject(ProjectSchema(types={}, links={}, fields={}), toml)


def test_missing_toml_is_reported_clearly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="ubproject.toml が見つかりません"):
        merge_ubproject(ProjectSchema(types={}, links={}, fields={}), tmp_path / "none.toml")


# -----------------------------------------------------------------------------
# 名前の確認
# -----------------------------------------------------------------------------

def test_require_name_suggests_close_names() -> None:
    """名前を間違えたときは、使える名前の一覧と近い候補をメッセージに入れます。"""
    with pytest.raises(UnknownNameError) as info:
        require_name("need の型", "swr", ["sysreq", "swreq", "swverif"])
    message = str(info.value)
    assert "need の型「swr」はこのプロジェクトにありません" in message
    assert "使えるもの: swreq, swverif, sysreq" in message
    assert "近い候補: swreq" in message


def test_require_name_returns_the_name_when_found() -> None:
    assert require_name("リンク", "refines", ["refines", "verifies"]) == "refines"
