"""コードのトレースタグ（``@satisfies SWR_001`` など）を読むモジュールです。

トレースタグとは
----------------
コードのコメントに「このコードは、どの need（要件や設計）を満たすためのものか」を書いておく印です。
rp2040-temp-monitor（このツールのもとになったプロジェクト）では、Doxygen のコメントに
次のように書きます::

    /**
     * @brief 温度センサーから値を読みます。
     * @satisfies SWR_001
     */
    int32_t temp_sensor_read(void);

Doxygen（C のコメントから文書を作る道具）では、命令を ``@`` でも ``\\`` でも書けるので、
``\\satisfies SWR_001`` も同じように読みます。

読めるタグの書き方
------------------
タグの名前が ``satisfies`` のとき、次のどれでも読めます。

- ``@satisfies SWR_001``
- ``@satisfies SWR_001, SWR_002`` （「,」で区切って、いくつでも）
- ``@satisfies SWR_001 SWR_002`` （空白で区切っても、ID の形をしていれば読みます）
- ``@satisfies{SWR_001}`` や ``@satisfies {SWR_001, SWR_002}`` （中かっこで囲む形）

タグのすぐあとの語と、「,」のあとの語と、中かっこの中の語は、ID のつもりで書かれたはずです。
そこで、ID の形（設定の id_pattern）になっていなければ、書き間違いの候補として残します
（例：``@satisfies swr_001`` や ``@satisfies SWR-001``）。
空白で区切られた続きの語は、ID の形をしているときだけ読みます。
``@satisfies SWR_001 センサーの初期化`` のように、あとに説明を続けて書けるようにするためです。

タグは 1 行に書きます（次の行に続けて書いた ID は読みません）。

また、タグとして読むのは、行の始め・空白・コメントの記号（``/ * ! < # ; -``）のすぐあとに書かれ、
うしろに空白か ``{`` が続く（または行が終わる）ものだけです。
コメントの文の中で「タグ（@satisfies）を使います」のように名前を挙げただけのものを、
書き間違えたタグと取り違えないためです。

このモジュールの役目
--------------------
設定ファイルの [code] に書いたフォルダのファイルを読み、タグを集めて ``CodeIndex``（索引）に
まとめるところまでです。ID が needs.json に本当にあるかは、ここでは確かめません
（needs.json と照らし合わせるのは query.py です）。こうしておくと、コードの読み方だけを、
needs.json なしでテストできます。

タグはツールが呼ばれるたびにコードから直接読むので、needs.json と違って、
コードを直したら（ドキュメントをビルドし直さなくても）すぐに結果に反映されます。
"""
from __future__ import annotations

import dataclasses
import os
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from sphinx_needs_mcp.config import CodeConfig

# -----------------------------------------------------------------------------
# 定数
# -----------------------------------------------------------------------------

#: 1 回に読むファイルの数の上限です。
#: paths に大きすぎるフォルダ（たとえば SDK 全体）を書いてしまっても、
#: いつまでも読み続けずに返事ができるようにするための安全装置です。
MAX_CODE_FILES: int = 5000

#: 書き間違いの候補として語を残すときの、長さの上限です（長い文で結果がふくらまないように）。
MALFORMED_PREVIEW: int = 40

#: 「区切り（空白と ,）」と「語」の組を、前から順に見つけるための正規表現です。
_WORD_RE: re.Pattern[str] = re.compile(r"(?P<sep>[\s,]*)(?P<word>[^\s,{}]+)")

#: 中かっこで囲んだ形（``{SWR_001, SWR_002}``）を見つけるための正規表現です。
_BRACED_RE: re.Pattern[str] = re.compile(r"[ \t]*\{(?P<inside>[^}]*)\}")

#: 語の先頭の「ID に使える文字（英字・数字・_・-）が続く部分」を取り出す正規表現です。
#: ``SWR_001.`` や ``SWR_001（温度）`` から ``SWR_001`` だけを取り出すために使います。
_ID_RUN_RE: re.Pattern[str] = re.compile(r"[A-Za-z0-9_-]+")

#: 文字（英字・数字・かなや漢字など）を 1 つでも含むかを見る正規表現です。
#: 1 つも含まない語（``*/`` など）は、コメントの記号とみなします。
_HAS_TEXT_RE: re.Pattern[str] = re.compile(r"\w")


# -----------------------------------------------------------------------------
# データの入れ物
# -----------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class CodeTag:
    """コードに書かれたタグ 1 つ分です。

    Attributes:
        path: ファイルのパスです（設定ファイルのあるフォルダからの相対パスで、区切りは ``/``）。
        line: 行の番号です（1 から数えます）。
        tag: タグの名前です（例：``"satisfies"``）。
        ids: 読み取った ID です（書いた順）。
        malformed: ID のつもりで書かれたのに、ID の形になっていない語です（書き間違いの候補）。
    """

    path: str
    line: int
    tag: str
    ids: tuple[str, ...]
    malformed: tuple[str, ...] = ()

    @property
    def location(self) -> str:
        """「ファイル:行」の形の場所です（need の source と同じ形にそろえています）。"""
        return f"{self.path}:{self.line}"


@dataclasses.dataclass(frozen=True)
class CodeIndex:
    """コードから集めたタグの索引です。

    Attributes:
        config: 読むときに使った設定（[code]）です。
        files: 読んだファイルのパスの一覧です（設定ファイルのあるフォルダからの相対パス）。
        tags: 見つけたタグの一覧です（ファイルの順、行の順）。
        missing_paths: paths に書いたのに見つからなかったものです。
        truncated: ファイルの数が上限（MAX_CODE_FILES）に達して、途中で読むのをやめたかどうかです。
    """

    config: CodeConfig
    files: tuple[str, ...] = ()
    tags: tuple[CodeTag, ...] = ()
    missing_paths: tuple[str, ...] = ()
    truncated: bool = False

    def locations(self, need_id: str) -> dict[str, list[str]]:
        """need を参照しているコードの場所を、タグの名前ごとに返します。

        Args:
            need_id: need の ID です。

        Returns:
            タグの名前 → 場所（「ファイル:行」）の一覧です。参照がなければ空の辞書です。
            例：``{"satisfies": ["src/temp_sensor.c:12"], "verifies": ["test/test_temp.c:30"]}``
        """
        found: dict[str, list[str]] = {}
        for tag in self.tags:
            if need_id in tag.ids:
                found.setdefault(tag.tag, []).append(tag.location)
        return found

    def files_for(self, need_ids: Iterable[str]) -> list[dict[str, Any]]:
        """指定した need のどれかを参照しているファイルを返します。

        impact（変更の影響範囲）で、「見直しが必要かもしれないコード」を示すのに使います。

        Args:
            need_ids: need の ID の集まりです。

        Returns:
            ``{"path": ファイル, "needs": そのファイルで参照している ID の一覧}`` の一覧です（パスの順）。
        """
        wanted: set[str] = set(need_ids)
        by_file: dict[str, set[str]] = {}
        for tag in self.tags:
            hits: set[str] = wanted.intersection(tag.ids)
            if hits:
                by_file.setdefault(tag.path, set()).update(hits)
        return [{"path": path, "needs": sorted(ids)} for path, ids in sorted(by_file.items())]


# -----------------------------------------------------------------------------
# コードを読む
# -----------------------------------------------------------------------------

def scan_code(config: CodeConfig) -> CodeIndex:
    """[code] の設定に従ってコードを読み、タグの索引を作ります。

    Args:
        config: [code] の設定です。

    Returns:
        見つけたタグの索引です。
    """
    tag_re: re.Pattern[str] = tag_pattern(config.tags)
    id_re: re.Pattern[str] = re.compile(config.id_pattern)

    files: list[str] = []
    tags: list[CodeTag] = []
    missing: list[str] = []
    truncated: bool = False
    seen: set[str] = set()  # paths が重なっていても（例：src と src/a.c）、同じファイルを 2 回読まないため

    for entry in config.paths:
        target: Path = config.root / entry
        if not target.exists():
            # まだフォルダを作っていない段階もあるので、エラーにはせず、結果で知らせます。
            missing.append(entry)
            continue
        for file in _files_under(target, config.extensions):
            shown: str = _display_path(file, config.root)
            if shown in seen:
                continue
            if len(files) >= MAX_CODE_FILES:
                truncated = True
                break
            seen.add(shown)
            files.append(shown)
            tags.extend(_tags_in_file(file, shown, tag_re, id_re))
        if truncated:
            break

    return CodeIndex(
        config=config,
        files=tuple(sorted(files)),
        tags=tuple(sorted(tags, key=lambda tag: (tag.path, tag.line))),
        missing_paths=tuple(missing),
        truncated=truncated,
    )


def tag_pattern(tags: Iterable[str]) -> re.Pattern[str]:
    """タグ（``@satisfies`` や ``\\satisfies``）を見つける正規表現を作ります。

    次のものは、タグとみなしません（このモジュールの先頭の説明も見てください）。

    - 前に、空白やコメントの記号以外の文字があるもの
      （``foo@satisfies`` や、文の中の「（@satisfies）」）
    - うしろに、空白・``{``・行の終わり以外が続くもの
      （``@satisfies_all`` のような別の名前や、「@satisfies）」）

    Args:
        tags: タグの名前の一覧です（``@`` や ``\\`` は付けません）。

    Returns:
        タグの名前を ``tag`` という名前の組（グループ）で取り出せる正規表現です。
    """
    # 長い名前から先に試すように並べます（短い名前が長い名前の一部に当てはまらないように）。
    names: str = "|".join(re.escape(name) for name in sorted(tags, key=len, reverse=True))
    # (?<![^...]) は「直前の文字が [...] のどれか、または行の始め」という意味です。
    # (?=[\s{]|$) は「直後が空白か { か、行の終わり」という意味です（その文字は読み進めません）。
    return re.compile(rf"(?<![^\s/*!<#;\-])[@\\](?P<tag>{names})(?=[\s{{]|$)")


def parse_tag_ids(rest: str, id_re: re.Pattern[str]) -> tuple[list[str], list[str]]:
    """タグのあとに続く文字から、ID を読み取ります。

    読み方は、このモジュールの先頭の説明（「読めるタグの書き方」）のとおりです。

    Args:
        rest: 行のうち、タグ（``@satisfies``）より後ろの部分です。
        id_re: ID の形を表す正規表現です。

    Returns:
        （読み取った ID の一覧, ID の形になっていない語の一覧）の組です。
    """
    braced: re.Match[str] | None = _BRACED_RE.match(rest)
    if braced is not None:
        # 中かっこの中は、すべて ID のつもりで書かれているはずなので、1 語ずつ確かめます。
        ids: list[str] = []
        malformed: list[str] = []
        for word in re.split(r"[\s,]+", braced.group("inside")):
            if not word:
                continue
            found: str | None = _leading_id(word, id_re)
            if found is not None:
                ids.append(found)
            else:
                malformed.append(_preview(word))
        return ids, malformed

    ids = []
    malformed = []
    for index, match in enumerate(_WORD_RE.finditer(rest)):
        word: str = match.group("word")
        if not _HAS_TEXT_RE.search(word):
            break  # 「*/」のようなコメントの記号まで来たら、タグはそこで終わりです
        # 最初の語と「,」のあとの語は、ID のつもりで書かれているはずです。
        expects_id: bool = index == 0 or "," in match.group("sep")
        found = _leading_id(word, id_re)
        if found is not None:
            ids.append(found)
        elif expects_id:
            malformed.append(_preview(word))
        else:
            break  # 空白のあとの、ID の形でない語からは、説明の文とみなします
    return ids, malformed


# -----------------------------------------------------------------------------
# 内部で使う小さな関数
# -----------------------------------------------------------------------------

def _files_under(target: Path, extensions: tuple[str, ...]) -> Iterator[Path]:
    """target がファイルならそれを、フォルダなら、その下にある読むべきファイルを順に返します。"""
    if target.is_file():
        # paths にファイルを直接書いたときは、拡張子にかかわらず読みます（書いた人の意図を優先します）。
        yield target
        return
    for dirpath, dirnames, filenames in os.walk(target):
        # 「.」で始まるフォルダ（.git や .venv など）は、プロジェクトのコードではないので入りません。
        # dirnames を書き換えると、os.walk はそのフォルダに入らなくなります。
        dirnames[:] = sorted(name for name in dirnames if not name.startswith("."))
        for name in sorted(filenames):
            if not name.startswith(".") and Path(name).suffix.lower() in extensions:
                yield Path(dirpath) / name


def _tags_in_file(
    file: Path,
    shown: str,
    tag_re: re.Pattern[str],
    id_re: re.Pattern[str],
) -> list[CodeTag]:
    """ファイル 1 つからタグを集めます。

    UTF-8 として読めない文字（Shift_JIS のコメントなど）は、別の文字に置き換えて読み進めます。
    タグと ID は英数字なので、コメントの日本語が読めなくても、タグは正しく読めるからです。
    """
    try:
        text: str = file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []  # 読めないファイル（権限がないなど）は飛ばします
    if tag_re.search(text) is None:
        return []  # タグが 1 つもないファイルは、1 行ずつ見るまでもありません

    found: list[CodeTag] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for match in tag_re.finditer(line):
            ids, malformed = parse_tag_ids(line[match.end():], id_re)
            found.append(CodeTag(
                path=shown,
                line=number,
                tag=match.group("tag"),
                ids=tuple(ids),
                malformed=tuple(malformed),
            ))
    return found


def _leading_id(word: str, id_re: re.Pattern[str]) -> str | None:
    """語の先頭が ID の形なら、その ID を返します。

    ``SWR_001.`` や ``SWR_001（温度）`` のように、ID のすぐあとに記号や説明が続いていても読みます。
    ``SWR_001x`` のように、英字・数字・_ が続いているときは、ID とはみなしません。
    """
    run: re.Match[str] | None = _ID_RUN_RE.match(word)
    if run is None:
        return None
    candidate: str = run.group(0)
    return candidate if id_re.fullmatch(candidate) else None


def _display_path(file: Path, root: Path) -> str:
    """結果に出すパス（root からの相対パスで、区切りは ``/``）を作ります。"""
    try:
        return Path(os.path.relpath(file, root)).as_posix()
    except ValueError:
        # Windows で、ドライブが違うと相対パスにできないので、そのままのパスを使います。
        return file.as_posix()


def _preview(word: str) -> str:
    """書き間違いの候補として残す語を、長すぎないように短くします。"""
    return word if len(word) <= MALFORMED_PREVIEW else word[: MALFORMED_PREVIEW - 1] + "…"
