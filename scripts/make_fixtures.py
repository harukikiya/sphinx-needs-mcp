#!/usr/bin/env python3
"""テスト用の needs.json（fixture）を、本物の sphinx-needs で作り直すスクリプトです。

なぜ手書きではなく、毎回ビルドして作るのか
--------------------------------------------
この MCP サーバーは、sphinx-needs が出力する needs.json の形に頼って動きます。
手で書いた JSON でテストすると、「テストは通るのに、本物の needs.json では動かない」
ということが起こり得ます。そこで、小さなサンプルプロジェクトを本物の sphinx-needs で
ビルドし、その出力をそのまま fixture として使います。

出力先のファイル名には sphinx-needs の版（例: 9.3）を入れます。
版ごとに別のファイルを持つことで、古い版の needs.json にも対応できているかを確かめられます。

使い方（リポジトリのルートで実行します）
----------------------------------------
最新の版（uv.lock で固定した版）で作るとき::

    uv run --group fixtures python scripts/make_fixtures.py

rp2040-temp-monitor で使っている 8.0 で作るとき（その場限りの環境を uv が用意します）::

    uv run --no-project --with sphinx==9.1.0 --with sphinx-needs==8.0.0 \\
        --with myst-parser==5.0.0 python scripts/make_fixtures.py

CI では、作り直した結果がコミット済みの fixture と一致するかを確かめています。
一致しないときは、sphinx-needs の出力が変わったということなので、このスクリプトで
作り直してからコミットしてください。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path
from typing import Any

#: リポジトリのルート（このファイルは scripts/ の直下にあります）
REPO_ROOT: Path = Path(__file__).resolve().parent.parent

#: サンプルプロジェクトの原稿があるフォルダ
SAMPLE_DOCS: Path = REPO_ROOT / "tests" / "fixtures" / "sample_project" / "docs"

#: 作った fixture を置くフォルダ
FIXTURE_DIR: Path = REPO_ROOT / "tests" / "fixtures"

#: needs.json に入る「出力した日時」を、この値に置き換えます。
#: 日時はビルドのたびに変わるので、そのままだと差分が毎回出てしまうためです。
FIXED_TIMESTAMP: str = "2026-01-01T00:00:00"


def build_needs_json(docs_dir: Path, out_dir: Path) -> Path:
    """sphinx-build を needs ビルダーで動かし、needs.json を作ります。

    needs ビルダー（``-b needs``）は HTML を作らず needs.json だけを出すので、速く終わります。
    ``-W`` を付けて、警告が出たら失敗にします。サンプルの原稿に誤りがあると、
    気づかないまま壊れた fixture を作ってしまうからです。

    Args:
        docs_dir: conf.py がある原稿のフォルダ。
        out_dir: 出力先のフォルダ（一時フォルダを渡します）。

    Returns:
        できあがった needs.json のパス。
    """
    command: list[str] = [
        sys.executable, "-m", "sphinx",
        "-b", "needs",  # needs.json だけを出すビルダー
        "-W",  # 警告をエラーとして扱う
        "-q",  # 進み具合の表示を減らす
        str(docs_dir), str(out_dir),
    ]
    subprocess.run(command, check=True)
    return out_dir / "needs.json"


def normalize(data: dict[str, Any]) -> dict[str, Any]:
    """ビルドのたびに変わる値（日時）を固定の値に置き換えます。

    needs.json には、ファイル全体と、版ごとの2か所に ``created`` があります。
    どちらも同じ固定値にそろえます。

    Args:
        data: 読み込んだ needs.json の中身。この辞書を直接書き換えます。

    Returns:
        書き換えた後の同じ辞書。
    """
    data["created"] = FIXED_TIMESTAMP
    for version_data in data.get("versions", {}).values():
        version_data["created"] = FIXED_TIMESTAMP
    return data


def main() -> None:
    """サンプルをビルドし、版の番号を付けた名前で fixture を保存します。"""
    # 例: "9.3.0" → "9.3"。パッチ番号（最後の数字）では needs.json の形は変わらない前提です。
    major_minor: str = ".".join(version("sphinx-needs").split(".")[:2])
    target: Path = FIXTURE_DIR / f"needs-sphinx-needs-{major_minor}.json"

    # ビルドの出力は一時フォルダに出し、必要な needs.json だけを取り出します。
    with tempfile.TemporaryDirectory() as tmp:
        built: Path = build_needs_json(SAMPLE_DOCS, Path(tmp))
        data: dict[str, Any] = normalize(json.loads(built.read_text(encoding="utf-8")))

    # sort_keys と indent を付けて書くと、差分が読みやすく、毎回同じ並びになります。
    target.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"fixture を作りました: {target.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
