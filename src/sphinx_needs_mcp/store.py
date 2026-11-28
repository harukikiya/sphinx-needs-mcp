"""needs.json を読み込み、問い合わせに使いやすい形にまとめるモジュールです。

needs.json とは
---------------
sphinx-needs は、ドキュメントをビルドするときに、すべての need（要件・設計・検証ケース
など）を 1 つの JSON ファイルに書き出せます。これが needs.json です。
conf.py で ``needs_build_json = True`` を設定するか、``sphinx-build -b needs`` で作れます。

needs.json のおおまかな形は次のとおりです::

    {
      "created": "出力した日時",
      "current_version": "版の名前（設定していなければ空文字）",
      "project": "プロジェクト名",
      "versions": {
        "<版の名前>": {
          "needs": { "<ID>": { need 1 件分のフィールド }, ... },
          "needs_schema": { 各フィールドの型や種類 }
        }
      }
    }

このモジュールは、ここから「今の版」の need とスキーマを取り出して ``NeedsStore`` にまとめます。
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

from sphinx_needs_mcp.schema import ProjectSchema, merge_ubproject, schema_from_needs_json

# -----------------------------------------------------------------------------
# 定数
# -----------------------------------------------------------------------------

#: needs.json の既定の場所です（コマンドを実行したフォルダからの相対パス）。
#: ``sphinx-build -b html docs _build/html`` でビルドしたときの出力先に合わせています。
DEFAULT_NEEDS_JSON: Path = Path("_build/html/needs.json")

#: 「原稿が needs.json より新しいか」を調べるときに見るファイルの拡張子です。
#: 原稿（.md / .rst）だけでなく、設定（conf.py / ubproject.toml）が変わってもビルドし直しが必要です。
WATCHED_SUFFIXES: frozenset[str] = frozenset({".md", ".rst", ".py", ".toml"})


# -----------------------------------------------------------------------------
# データの入れ物
# -----------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class NeedsStore:
    """読み込んだ needs.json の中身です。

    Attributes:
        needs: need の ID → need 1 件分の辞書（sphinx-needs が出力したそのままの形）。
        schema: プロジェクトのスキーマ（型・リンク・フィールド）。
        project: プロジェクト名。
        built_at: needs.json を出力した日時（ファイルに書かれている値）。
        generator: needs.json を作ったプログラムと版（例：``"sphinx_needs 9.3.0"``）。
        docs_dir: 原稿のフォルダ。need の場所（ファイルと行）を表示するときの先頭に付けます。
        stale_sources: needs.json より後に更新された原稿の一覧。空なら needs.json は最新です。
    """

    needs: dict[str, dict[str, Any]]
    schema: ProjectSchema
    project: str = ""
    built_at: str = ""
    generator: str = ""
    docs_dir: Path | None = None
    stale_sources: tuple[str, ...] = ()


class NeedsJsonError(ValueError):
    """needs.json の中身が想定した形になっていないときのエラーです。"""


# -----------------------------------------------------------------------------
# 読み込み
# -----------------------------------------------------------------------------

def load_store(
    needs_json: Path,
    ubproject: Path | None = None,
    docs_dir: Path | None = None,
) -> NeedsStore:
    """needs.json を読み込み、``NeedsStore`` にまとめます。

    Args:
        needs_json: needs.json のパスです。
        ubproject: ubproject.toml のパスです。指定すると、列挙値やリンクの呼び名を補います。
        docs_dir: 原稿のフォルダです。指定すると、原稿が needs.json より新しくないかも調べます。

    Returns:
        読み込んだ内容です。

    Raises:
        FileNotFoundError: needs.json（または指定した ubproject.toml）がないとき。
        NeedsJsonError: needs.json の形が想定と違うとき。
    """
    if not needs_json.is_file():
        raise FileNotFoundError(
            f"needs.json が見つかりません: {needs_json}。"
            "ドキュメントをビルドすると作られます"
            "（conf.py に needs_build_json = True を書くか、sphinx-build -b needs を使います）。"
        )

    try:
        data: dict[str, Any] = json.loads(needs_json.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise NeedsJsonError(f"{needs_json} を JSON として読めませんでした: {exc}") from exc

    version_data: dict[str, Any] = _current_version(data, needs_json)
    needs: Any = version_data.get("needs")
    if not isinstance(needs, dict):
        raise NeedsJsonError(f"{needs_json} に needs が見つかりません。")

    schema: ProjectSchema = schema_from_needs_json(version_data)
    if ubproject is not None:
        schema = merge_ubproject(schema, ubproject)

    creator: dict[str, Any] = version_data.get("creator") or {}
    generator: str = " ".join(
        str(part) for part in (creator.get("program"), creator.get("version")) if part
    )

    stale: tuple[str, ...] = ()
    if docs_dir is not None:
        stale = find_newer_sources(needs_json, docs_dir)

    return NeedsStore(
        needs=needs,
        schema=schema,
        project=str(data.get("project", "")),
        built_at=str(data.get("created", "")),
        generator=generator,
        docs_dir=docs_dir,
        stale_sources=stale,
    )


def _current_version(data: dict[str, Any], path: Path) -> dict[str, Any]:
    """needs.json から「今の版」のデータを選びます。

    ``current_version`` が指す版があればそれを使います。
    なければ、版の名前を並べて最後のもの（いちばん新しいと考えられるもの）を使います。
    版を設定していないプロジェクトでは、版の名前は空文字 ``""`` になっています。
    """
    versions: Any = data.get("versions")
    if not isinstance(versions, dict) or not versions:
        raise NeedsJsonError(f"{path} に versions が見つかりません。sphinx-needs の出力ですか？")
    current: Any = data.get("current_version")
    key: str = current if isinstance(current, str) and current in versions else sorted(versions)[-1]
    return versions[key]


def find_newer_sources(needs_json: Path, docs_dir: Path, limit: int = 5) -> tuple[str, ...]:
    """needs.json より後に更新された原稿を探します。

    原稿を直したのにビルドし直していないと、needs.json は古いままです。
    その状態で問い合わせると、古い情報をもとに判断してしまうので、先に気づけるようにします。

    ビルドの出力先（``_build``）や、``.`` で始まる隠しフォルダの中は見ません。

    Args:
        needs_json: needs.json のパスです。
        docs_dir: 原稿のフォルダです。存在しないときは何も調べません。
        limit: 返す件数の上限です（多すぎると読みにくいため）。

    Returns:
        needs.json より新しいファイルの、docs_dir からの相対パスです（名前の順）。
    """
    if not docs_dir.is_dir():
        return ()
    built: float = needs_json.stat().st_mtime
    newer: list[str] = sorted(
        path.relative_to(docs_dir).as_posix()
        for path in docs_dir.rglob("*")
        if path.is_file()
        and path.suffix in WATCHED_SUFFIXES
        and not _is_ignored(path.relative_to(docs_dir))
        and path.stat().st_mtime > built
    )
    return tuple(newer[:limit])


def _is_ignored(relative: Path) -> bool:
    """鮮度チェックで見なくてよい場所（ビルドの出力や隠しフォルダ）かどうかを判定します。"""
    return any(part == "_build" or part.startswith(".") for part in relative.parts[:-1])


# -----------------------------------------------------------------------------
# 表示用のヘルパー
# -----------------------------------------------------------------------------

def source_of(store: NeedsStore, need: dict[str, Any]) -> str | None:
    """need が書かれている場所を「ファイル:行」の形で返します。

    AI がこの場所を見れば、原稿のどこを直せばよいかがすぐ分かります。
    外部から取り込んだ need（原稿を持たないもの）は ``None`` になります。

    Args:
        store: 読み込んだ needs.json です（docs_dir を先頭に付けるために使います）。
        need: need 1 件分の辞書です。

    Returns:
        例：``"docs/software.md:12"``。docs_dir がなければ ``"software.md:12"``。
    """
    docname: Any = need.get("docname")
    if not docname:
        return None
    # docname は拡張子なし（例："common/20_software_requirements"）、doctype は拡張子（例：".md"）です。
    path: str = f"{docname}{need.get('doctype') or ''}"
    if store.docs_dir is not None:
        path = (store.docs_dir / path).as_posix()
    lineno: Any = need.get("lineno")
    return f"{path}:{lineno}" if lineno else path
