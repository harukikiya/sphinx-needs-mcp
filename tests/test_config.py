"""config.py のテストです。設定ファイルの読み込みと、書き間違いの知らせ方を確かめます。"""
from __future__ import annotations

from pathlib import Path

import pytest

from sphinx_needs_mcp.config import (
    DEFAULT_CODE_EXTENSIONS,
    DEFAULT_CODE_TAGS,
    DEFAULT_ID_PATTERN,
    Breakdown,
    CodeConfig,
    CodeRequirement,
    ConfigError,
    FieldRequirement,
    LinkRequirement,
    McpConfig,
    load_config,
)

from .conftest import SAMPLE_CONFIG, SAMPLE_PROJECT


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
        "approved-swreq-is-implemented",
    ]
    first = config.rules[0]
    assert first.select.types == ("swreq",)
    assert first.select.exclude_statuses == ("obsolete",)
    assert first.require == LinkRequirement(
        direction="incoming", link="verifies", min_count=1, linked_types=("swverif",),
    )
    assert config.watch_fields == ("tbd_items", "open_params")
    assert config.breakdowns == (Breakdown(type="swverif", field="environment"),)
    assert config.rules[-1].require == CodeRequirement(tag="satisfies", min_count=1)
    # paths の起点は、設定ファイルのあるフォルダです。
    assert config.code == CodeConfig(
        root=SAMPLE_CONFIG.parent,
        paths=("src", "unittest"),
        extensions=DEFAULT_CODE_EXTENSIONS,
        tags=("satisfies", "verifies"),
        id_pattern=DEFAULT_ID_PATTERN,
    )
    assert config.code.root == SAMPLE_PROJECT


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
    assert config.code is None


def test_code_section_uses_defaults(tmp_path: Path) -> None:
    """[code] は paths だけ書けば、ほかは既定の値になります。"""
    config = load_config(write_config(tmp_path, '[code]\npaths = "src"\n'))
    assert config.code == CodeConfig(root=tmp_path, paths=("src",))
    assert config.code.extensions == DEFAULT_CODE_EXTENSIONS
    assert config.code.tags == DEFAULT_CODE_TAGS


def test_code_tags_and_extensions_are_tidied(tmp_path: Path) -> None:
    """``@satisfies`` と ``satisfies``、``C`` と ``.c`` は、それぞれ同じものとして扱います。"""
    config = load_config(write_config(tmp_path, (
        '[code]\npaths = ["src"]\n'
        'tags = ["@satisfies", "\\\\verifies", "satisfies"]\n'
        'extensions = ["C", ".h", ".c"]\n'
    )))
    assert config.code is not None
    assert config.code.tags == ("satisfies", "verifies")
    assert config.code.extensions == (".c", ".h")


def test_code_requirement_is_read(tmp_path: Path) -> None:
    config = load_config(write_config(tmp_path, (
        '[[rules]]\nid = "implemented"\nrequire = { code = "@satisfies", min = 2 }\n'
        '[code]\npaths = ["src"]\n'
    )))
    assert config.rules[0].require == CodeRequirement(tag="satisfies", min_count=2)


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
            "incoming・outgoing・field・code のどれか 1 つだけ",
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
            "min は incoming・outgoing・code と一緒に使います",
            id="min-with-field",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { field = "x", linked_type = "swreq" }\n',
            "linked_type は incoming・outgoing と一緒に使います",
            id="linked-type-with-field",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { code = "satisfies", linked_type = "swreq" }\n'
            '[code]\npaths = ["src"]\n',
            "linked_type は incoming・outgoing と一緒に使います",
            id="linked-type-with-code",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { code = "satisfies", empty = true }\n'
            '[code]\npaths = ["src"]\n',
            "empty は field と一緒に使います",
            id="empty-with-code",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { code = "satisfies" }\n',
            'rules[1]（id = "a"）.require.code: コードの条件を使うには、'
            "読むフォルダなどを書いた [code] も必要です",
            id="code-rule-without-code-section",
        ),
        pytest.param(
            '[[rules]]\nid = "a"\nrequire = { code = "implements" }\n[code]\npaths = ["src"]\n',
            "タグ「implements」は [code] の tags にありません。使えるもの: satisfies",
            id="code-rule-with-unknown-tag",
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
        pytest.param('code = "src"\n', "code は [code] の表として", id="code-not-table"),
        pytest.param(
            '[code]\ntags = ["satisfies"]\n',
            "code: paths（読むフォルダやファイル）を書いてください",
            id="code-without-paths",
        ),
        pytest.param("[code]\npaths = []\n", "code.paths: 空でないパスを 1 つ以上", id="code-empty-paths"),
        pytest.param(
            '[code]\npaths = ["src"]\nextension = [".c"]\n',
            "「extensions」の書き間違いではありませんか",
            id="code-unknown-key",
        ),
        pytest.param(
            '[code]\npaths = ["src"]\ntags = ["sat isfies"]\n',
            "英字・数字・_ だけを使ってください",
            id="code-tag-with-space",
        ),
        pytest.param(
            '[code]\npaths = ["src"]\nextensions = ["."]\n',
            "拡張子「.」の書き方を確かめてください",
            id="code-bad-extension",
        ),
        pytest.param(
            '[code]\npaths = ["src"]\nid_pattern = "[A-Z"\n',
            "code.id_pattern: 正規表現として読めませんでした",
            id="code-broken-id-pattern",
        ),
        pytest.param(
            '[code]\npaths = ["src"]\nid_pattern = "[A-Z]*"\n',
            "code.id_pattern: 空の文字にも当てはまってしまいます",
            id="code-id-pattern-matches-empty",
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
