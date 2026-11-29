"""config.py のテストです。設定ファイルの読み込みと、書き間違いの知らせ方を確かめます。"""
from __future__ import annotations

from pathlib import Path

import pytest

from sphinx_needs_mcp.config import (
    Breakdown,
    ConfigError,
    FieldRequirement,
    LinkRequirement,
    McpConfig,
    load_config,
)


def write_config(tmp_path: Path, text: str) -> Path:
    """一時フォルダに設定ファイルを書き、そのパスを返します。"""
    path = tmp_path / "sphinx-needs-mcp.toml"
    path.write_text(text, encoding="utf-8")
    return path


# -----------------------------------------------------------------------------
# 正しく書いた設定を読めること
# -----------------------------------------------------------------------------

def test_sample_config_is_read(config: McpConfig) -> None:
    assert [rule.id for rule in config.rules] == [
        "swreq-is-verified",
        "swreq-refines-sysreq",
        "sysreq-is-refined",
        "approved-has-no-structural-tbd",
        "verification-has-environment",
    ]
    first = config.rules[0]
    assert first.select.types == ("swreq",)
    assert first.select.exclude_statuses == ("obsolete",)
    assert first.require == LinkRequirement(
        direction="incoming", link="verifies", min_count=1, linked_types=("swverif",),
    )
    assert config.watch_fields == ("tbd_items", "open_params")
    assert config.breakdowns == (Breakdown(type="swverif", field="environment"),)


def test_inline_and_split_tables_mean_the_same(tmp_path: Path) -> None:
    """``select = { ... }`` と ``[rules.select]`` のどちらで書いても、同じ規則になります。"""
    inline = load_config(write_config(tmp_path, (
        '[[rules]]\nid = "r"\n'
        'select = { type = "swreq" }\n'
        'require = { field = "layer" }\n'
    )))
    (tmp_path / "split").mkdir()
    split = load_config(write_config(tmp_path / "split", (
        '[[rules]]\nid = "r"\n'
        '[rules.select]\ntype = "swreq"\n'
        '[rules.require]\nfield = "layer"\n'
    )))
    assert inline.rules == split.rules


def test_a_single_string_and_a_list_mean_the_same(tmp_path: Path) -> None:
    """``status = "approved"`` と ``status = ["approved"]`` は同じ意味です。"""
    config = load_config(write_config(tmp_path, (
        '[[rules]]\nid = "one"\nselect = { status = "approved" }\nrequire = { field = "layer" }\n'
        '[[rules]]\nid = "list"\nselect = { status = ["approved"] }\nrequire = { field = "layer" }\n'
    )))
    assert config.rules[0].select == config.rules[1].select


def test_field_requirement_can_ask_for_empty(config: McpConfig) -> None:
    tbd_rule = next(rule for rule in config.rules if rule.id == "approved-has-no-structural-tbd")
    assert tbd_rule.require == FieldRequirement(field="tbd_items", empty=True)


def test_empty_file_means_no_rules(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, "# 何も書いていない設定ファイル\n"))
    assert config.rules == ()
    assert config.watch_fields == ()


# -----------------------------------------------------------------------------
# 書き間違いを、場所と直し方が分かるエラーにすること
# -----------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            '[[rules]]\nrequire = { field = "layer" }\n',
            "rules[1]: id（規則の名前）を文字列で書いてください",
            id="id-missing",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { field = "x" }\n'
            '[[rules]]\nid = "a"\nrequire = { field = "y" }\n',
            "id「a」が 2 回使われています",
            id="id-duplicated",
        ),
        pytest.param(
            '[[rule]]\nid = "a"\n',
            "「rules」の書き間違いではありませんか",
            id="unknown-top-level-key",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nselect = { staus = "approved" }\nrequire = { field = "x" }\n',
            "「status」の書き間違いではありませんか",
            id="unknown-select-key",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\n',
            'rules[1]（id = "a"）: require（満たすべき条件）がありません',
            id="require-missing",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { incoming = "verifies", field = "x" }\n',
            "incoming・outgoing・field のどれか 1 つだけ",
            id="two-kinds-of-requirement",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { incoming = "verifies", min = 0 }\n',
            "min: 1 以上の整数",
            id="min-zero",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { incoming = "verifies", min = true }\n',
            "min: 1 以上の整数",
            id="min-bool",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { incoming = "verifies", empty = true }\n',
            "empty は field と一緒に使います",
            id="empty-with-link",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { field = "x", min = 2 }\n',
            "min と linked_type は incoming・outgoing と一緒に使います",
            id="min-with-field",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nselect = { status = 1 }\nrequire = { field = "x" }\n',
            "select.status: 文字列か、文字列のリスト",
            id="status-not-string",
        ),
        pytest.param(
            'rules = "a"\n',
            "rules は [[rules]] の形",
            id="rules-not-array",
        ),
        pytest.param(
            "[watch]\nfields = 1\n",
            "watch.fields: 文字列か、文字列のリスト",
            id="watch-fields-not-string",
        ),
        pytest.param(
            '[[watch.breakdowns]]\ntype = "swverif"\n',
            "watch.breakdowns[1]: type と field の両方",
            id="breakdown-without-field",
        ),
    ],
)
def test_mistakes_are_reported_with_place_and_fix(tmp_path: Path, text: str, expected: str) -> None:
    with pytest.raises(ConfigError) as info:
        load_config(write_config(tmp_path, text))
    assert expected in str(info.value)


def test_broken_toml_is_reported_clearly(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="TOML として読めませんでした"):
        load_config(write_config(tmp_path, "[[rules]\n"))


def test_missing_file_is_reported_clearly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="設定ファイルが見つかりません"):
        load_config(tmp_path / "none.toml")
