"""code.py のテストです。コードのタグ（@satisfies など）の読み方を確かめます。

サンプルプロジェクトのコード（tests/fixtures/sample_project）には、次のタグがあります::

    src/can_frame.c:13             @satisfies SWR_001, SWR_003
    src/old_protocol.c:10          @satisfies SWR_004
    src/old_protocol.c:17-19       わざと間違えたタグ（SWR_999、swr_003、ID なし）
    src/temp_sensor.c:11           @satisfies{SWR_001}
    src/temp_sensor.h:14           @satisfies SWR_001
    unittest/test_temp_sensor.c:12 @verifies SWR_001

src/notes.txt（拡張子が違う）と src/.backup/（「.」で始まるフォルダ）にもタグがありますが、
読まないことを確かめるために置いています。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from sphinx_needs_mcp import code
from sphinx_needs_mcp.code import CodeIndex, CodeTag, parse_tag_ids, scan_code, tag_pattern
from sphinx_needs_mcp.config import DEFAULT_ID_PATTERN, CodeConfig

from .conftest import SAMPLE_PROJECT

#: テストで使う「ID の形」です（既定の形）。
ID_RE: re.Pattern[str] = re.compile(DEFAULT_ID_PATTERN)


#: read_line が返す 1 件分の形です（タグの名前, 読み取った ID, ID の形でない語）。
Found = tuple[str, list[str], list[str]]


def read_line(line: str, tags: tuple[str, ...] = ("satisfies", "verifies")) -> list[Found]:
    """1 行からタグを読み、（タグの名前, ID, ID の形でない語）の一覧を返します。"""
    found: list[Found] = []
    for match in tag_pattern(tags).finditer(line):
        ids, malformed = parse_tag_ids(line[match.end():], ID_RE)
        found.append((match.group("tag"), ids, malformed))
    return found


# -----------------------------------------------------------------------------
# サンプルプロジェクトのコード
# -----------------------------------------------------------------------------

def test_sample_code_is_indexed(code_index: CodeIndex) -> None:
    assert code_index.files == (
        "src/can_frame.c",
        "src/old_protocol.c",
        "src/temp_sensor.c",
        "src/temp_sensor.h",
        "unittest/test_temp_sensor.c",
    )
    assert code_index.tags == (
        CodeTag("src/can_frame.c", 13, "satisfies", ("SWR_001", "SWR_003")),
        CodeTag("src/old_protocol.c", 10, "satisfies", ("SWR_004",)),
        CodeTag("src/old_protocol.c", 17, "satisfies", ("SWR_999",)),
        CodeTag("src/old_protocol.c", 18, "satisfies", (), ("swr_003",)),
        CodeTag("src/old_protocol.c", 19, "satisfies", ()),
        CodeTag("src/temp_sensor.c", 11, "satisfies", ("SWR_001",)),
        CodeTag("src/temp_sensor.h", 14, "satisfies", ("SWR_001",)),
        CodeTag("unittest/test_temp_sensor.c", 12, "verifies", ("SWR_001",)),
    )
    assert code_index.missing_paths == ()
    assert code_index.truncated is False


def test_other_extensions_and_hidden_folders_are_not_read(code_index: CodeIndex) -> None:
    """src/notes.txt と src/.backup/old_copy.c にも SWR_002 のタグがありますが、読みません。"""
    assert not any(file.endswith("notes.txt") or ".backup" in file for file in code_index.files)
    assert code_index.locations("SWR_002") == {}


def test_locations_are_grouped_by_tag(code_index: CodeIndex) -> None:
    assert code_index.locations("SWR_001") == {
        "satisfies": ["src/can_frame.c:13", "src/temp_sensor.c:11", "src/temp_sensor.h:14"],
        "verifies": ["unittest/test_temp_sensor.c:12"],
    }


def test_files_for_lists_files_and_their_needs(code_index: CodeIndex) -> None:
    assert code_index.files_for(["SWR_003", "SWR_004", "SYS_001"]) == [
        {"path": "src/can_frame.c", "needs": ["SWR_003"]},
        {"path": "src/old_protocol.c", "needs": ["SWR_004"]},
    ]


# -----------------------------------------------------------------------------
# タグの書き方
# -----------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param(" * @satisfies SWR_001", [("satisfies", ["SWR_001"], [])], id="basic"),
        pytest.param(" * \\satisfies SWR_001", [("satisfies", ["SWR_001"], [])], id="backslash"),
        pytest.param(
            " * @satisfies SWR_001, SWR_003", [("satisfies", ["SWR_001", "SWR_003"], [])], id="comma",
        ),
        pytest.param(
            " * @satisfies SWR_001 SWR_002 の初期化",
            [("satisfies", ["SWR_001", "SWR_002"], [])],
            id="spaces-then-explanation",
        ),
        pytest.param(" * @satisfies{SWR_001}", [("satisfies", ["SWR_001"], [])], id="braces"),
        pytest.param(
            " * @satisfies {SWR_001, SWR_002}", [("satisfies", ["SWR_001", "SWR_002"], [])], id="braces-list",
        ),
        pytest.param(" * @satisfies{SWR_001", [("satisfies", ["SWR_001"], [])], id="brace-not-closed"),
        pytest.param("/** @satisfies SWR_001 */", [("satisfies", ["SWR_001"], [])], id="comment-end"),
        pytest.param("/**@satisfies SWR_001*/", [("satisfies", ["SWR_001"], [])], id="no-spaces"),
        pytest.param("//! @satisfies SWR_001", [("satisfies", ["SWR_001"], [])], id="doxygen-line"),
        pytest.param(" * @satisfies SWR_001.", [("satisfies", ["SWR_001"], [])], id="period"),
        pytest.param(
            " * @satisfies SWR_001（温度の読み出し）",
            [("satisfies", ["SWR_001"], [])],
            id="japanese-after-id",
        ),
        pytest.param(
            "// @satisfies SWR_001 @verifies SWR_002",
            [("satisfies", ["SWR_001"], []), ("verifies", ["SWR_002"], [])],
            id="two-tags-on-a-line",
        ),
    ],
)
def test_tag_forms(line: str, expected: list[Found]) -> None:
    assert read_line(line) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param(" * @satisfies swr_001", [("satisfies", [], ["swr_001"])], id="lowercase"),
        pytest.param(" * @satisfies SWR-001", [("satisfies", [], ["SWR-001"])], id="hyphen"),
        pytest.param(" * @satisfies SWR_001x", [("satisfies", [], ["SWR_001x"])], id="letter-after-id"),
        pytest.param(
            " * @satisfies SWR_001, swr_002", [("satisfies", ["SWR_001"], ["swr_002"])], id="after-comma",
        ),
        pytest.param(
            " * @satisfies {SWR_001, swr_2}", [("satisfies", ["SWR_001"], ["swr_2"])], id="inside-braces",
        ),
        pytest.param(" * @satisfies", [("satisfies", [], [])], id="no-id"),
        pytest.param("/** @satisfies */", [("satisfies", [], [])], id="no-id-before-comment-end"),
    ],
)
def test_mistakes_are_kept_as_candidates(line: str, expected: list[Found]) -> None:
    """ID のつもりで書かれた語が ID の形でなければ、書き間違いの候補として残します。"""
    assert read_line(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(" * コードのタグ（@satisfies）を使います", id="in-japanese-parentheses"),
        pytest.param(" * 書き方は（@satisfies{ID}）です", id="braces-in-a-sentence"),
        pytest.param(" * `@satisfies` を使います", id="backquotes"),
        pytest.param(" * mail: foo@satisfies.example", id="mail-address"),
        pytest.param(" * @satisfies_all SWR_001", id="longer-name"),
        pytest.param(" * @Satisfies SWR_001", id="different-case"),
    ],
)
def test_mentions_in_sentences_are_not_tags(line: str) -> None:
    """コメントの文の中で名前を挙げただけのものは、タグとして読みません。"""
    assert read_line(line) == []


def test_custom_id_pattern() -> None:
    """id_pattern を変えれば、``REQ-001`` のような形の ID も読めます。"""
    ids, malformed = parse_tag_ids(" REQ-001, REQ-002", re.compile(r"REQ-[0-9]+"))
    assert (ids, malformed) == (["REQ-001", "REQ-002"], [])


def test_long_mistakes_are_shortened() -> None:
    word = "あ" * 100
    _, malformed = parse_tag_ids(f" {word}", ID_RE)
    assert len(malformed[0]) == code.MALFORMED_PREVIEW
    assert malformed[0].endswith("…")


# -----------------------------------------------------------------------------
# ファイルの選び方
# -----------------------------------------------------------------------------

def make_code_config(root: Path, *paths: str, **options: tuple[str, ...]) -> CodeConfig:
    """テスト用の [code] の設定を作ります。"""
    return CodeConfig(root=root, paths=paths, **options)


def test_missing_paths_are_reported_without_error(tmp_path: Path) -> None:
    """まだフォルダを作っていない段階もあるので、エラーにはせず、結果で知らせます。"""
    index = scan_code(make_code_config(tmp_path, "src"))
    assert index.missing_paths == ("src",)
    assert index.files == ()


def test_a_file_written_in_paths_is_read_whatever_its_extension() -> None:
    index = scan_code(make_code_config(SAMPLE_PROJECT, "src/notes.txt"))
    assert index.locations("SWR_002") == {"satisfies": ["src/notes.txt:2"]}


def test_overlapping_paths_read_each_file_once() -> None:
    index = scan_code(make_code_config(SAMPLE_PROJECT, "src", "src/temp_sensor.c"))
    assert index.files.count("src/temp_sensor.c") == 1


def test_extensions_can_be_changed() -> None:
    index = scan_code(make_code_config(SAMPLE_PROJECT, "src", extensions=(".h",)))
    assert index.files == ("src/temp_sensor.h",)


def test_files_that_are_not_utf8_are_still_read(tmp_path: Path) -> None:
    """Shift_JIS のコメントがあるファイルでも、英数字のタグは読めます。"""
    (tmp_path / "legacy.c").write_bytes("/* 温度を読む @satisfies SWR_001 */\n".encode("shift_jis"))
    index = scan_code(make_code_config(tmp_path, "."))
    assert index.locations("SWR_001") == {"satisfies": ["legacy.c:1"]}


def test_scan_stops_at_the_file_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """大きすぎるフォルダを指定しても、上限で止まり、止まったことを知らせます。"""
    for number in range(3):
        (tmp_path / f"file{number}.c").write_text("/* @satisfies SWR_001 */\n", encoding="utf-8")
    monkeypatch.setattr(code, "MAX_CODE_FILES", 2)
    index = scan_code(make_code_config(tmp_path, "."))
    assert index.truncated is True
    assert len(index.files) == 2
