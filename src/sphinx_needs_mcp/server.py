"""query.py の関数を、MCP のツールとして公開するモジュールです。

MCP とは
--------
MCP（Model Context Protocol）は、AI のアプリ（Claude Code など）と外部の道具を
つなぐための決まりごと（プロトコル）です。この MCP サーバーを登録すると、AI は
「get_need」などのツールを、関数のように呼び出せるようになります。

このモジュールの役目
--------------------
中身の処理はすべて query.py にあります。ここでは、それを MCP のツールとして
登録することと、エラーを AI に伝わる形に変えることだけをしています（薄い殻）。

ツールはすべて読み取り専用で、ファイルを書き換えません。
合否の判定は Sphinx のビルド（needs_warnings）に任せ、この MCP は「調べるための道具」にとどめます。

注意：標準出力に print() しないこと
-----------------------------------
stdio（標準入出力）でつなぐとき、標準出力は AI とのやり取り（JSON-RPC）専用の通り道です。
print() で何かを書くと、やり取りが壊れてしまいます。ログは必ず標準エラー出力に出します。
"""
from __future__ import annotations

import argparse
import contextlib
import logging
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from sphinx_needs_mcp import __version__, matrices, query, rules
from sphinx_needs_mcp.code import CodeIndex, scan_code
from sphinx_needs_mcp.config import DEFAULT_CONFIG, ConfigError, McpConfig, load_config
from sphinx_needs_mcp.schema import SchemaError, UnknownNameError
from sphinx_needs_mcp.store import DEFAULT_NEEDS_JSON, NeedsJsonError, NeedsStore, load_store

# -----------------------------------------------------------------------------
# 定数
# -----------------------------------------------------------------------------

#: すべてのツールに付ける注釈です。
#: 「読み取りだけ」「何度呼んでも同じ結果」「外部と通信しない」ことを AI のアプリに伝えます。
#: アプリはこれを見て、確認なしで呼んでよいかなどを判断できます。
READ_ONLY: ToolAnnotations = ToolAnnotations(
    read_only_hint=True,
    idempotent_hint=True,
    open_world_hint=False,
)

#: 接続したときに AI へ渡す「使い方の説明」です。AI がツールを選ぶ手がかりになります。
INSTRUCTIONS: str = (
    "sphinx-needs が出力した needs.json から、要件・設計・検証ケースなどの need を引きます。"
    "need の型やリンクの名前はプロジェクトごとに違うので、最初に describe_project で確かめてください。"
    "ID が分かっていれば get_need、分からなければ search_needs、"
    "1 つの need の上流・下流は trace、全体の状況は status_report を使います。"
    "変更した（する）need の ID をまとめて impact に渡すと、見直しが必要な下流の need が重複なく分かります。"
    "設定ファイル（sphinx-needs-mcp.toml）に網羅の規則があれば、check_rules で"
    "規則を守れていない need とその理由が分かります。"
    "観点マトリクス（行 × 列の表）があれば、check_matrices で、セルの need がない組み合わせ（穴）と"
    "埋まっていないセルが分かります。"
    "設定ファイルに [code] があれば、get_need の結果にコードの場所が付き、"
    "needs_in_code でコードのタグ（@satisfies など）から need を引けます。"
    "ツールはすべて読み取り専用です。原稿を直したあとは、ドキュメントをビルドし直してから"
    "問い合わせてください（古い needs.json のときは、結果に warning が付きます）。"
    "コードのタグは、ビルドし直さなくても、すぐに結果に反映されます。"
)

#: ログの出力先の名前です。
log: logging.Logger = logging.getLogger("sphinx-needs-mcp")


# -----------------------------------------------------------------------------
# サーバー
# -----------------------------------------------------------------------------

def build_server(
    needs_json: Path,
    ubproject: Path | None = None,
    docs_dir: Path | None = None,
    config_path: Path | None = None,
) -> MCPServer:
    """9 つのツールを登録した MCP サーバーを作ります。

    パスを引数で受け取るのは、テストのときに小さな fixture を読ませるためです。

    Args:
        needs_json: 読み込む needs.json のパスです。
        ubproject: ubproject.toml のパスです（なくてもかまいません）。
        docs_dir: 原稿のフォルダです。指定すると、原稿が needs.json より新しくないかを調べます。
        config_path: 設定ファイル（sphinx-needs-mcp.toml）のパスです。
            ``None`` なら規則・注目するもの・コードの設定・観点マトリクスはありません
            （check_rules・check_matrices・needs_in_code はエラーを返します）。

    Returns:
        ツールを登録したサーバーです。
    """
    server = MCPServer(name="sphinx-needs", instructions=INSTRUCTIONS, version=__version__)

    def load() -> NeedsStore:
        # ツールが呼ばれるたびに needs.json を読み直します。
        # ビルドし直した結果がすぐ反映されるようにするためです。
        # 数百件程度なら数ミリ秒で読めるので、キャッシュ（覚えておく仕組み）は持ちません。
        return load_store(needs_json, ubproject=ubproject, docs_dir=docs_dir)

    def load_optional_config() -> McpConfig | None:
        # 設定ファイルも呼ばれるたびに読み直します。規則を直したら、すぐに効くようにするためです。
        return load_config(config_path) if config_path is not None else None

    def load_optional_code() -> CodeIndex | None:
        # コードのタグも呼ばれるたびに読み直します。
        # コードを直したら、すぐに結果に反映されるようにするためです。
        config: McpConfig | None = load_optional_config()
        if config is None or config.code is None:
            return None
        return scan_code(config.code)

    def run(func: Callable[[NeedsStore], dict[str, Any]]) -> dict[str, Any]:
        # どのツールも「読み込む → 問い合わせる → 鮮度の警告を添える」の流れは同じなので、
        # ここにまとめています。想定内の失敗は、AI に伝わるエラーに変えます。
        with _as_tool_error():
            store: NeedsStore = load()
            return _with_freshness(store, func(store))

    @server.tool(annotations=READ_ONLY)
    def describe_project() -> dict[str, Any]:
        """プロジェクトにどんな need の型・リンク・フィールドがあるかを返します。

        型やリンクの名前はプロジェクトごとに違います。
        search_needs や trace を使う前に、まずこれで名前を確かめてください。
        設定ファイルに網羅の規則があれば、その一覧（rules）も返します。
        観点マトリクスがあれば、その一覧（matrices）も返します。
        コードのタグを読む設定（[code]）があれば、読む場所とタグの名前（code）も返します。
        """
        def describe(store: NeedsStore) -> dict[str, Any]:
            result: dict[str, Any] = query.describe_project(store)
            config: McpConfig | None = load_optional_config()
            if config is not None and config.rules:
                result["rules"] = rules.rule_list(config)
            if config is not None and config.matrices:
                result["matrices"] = matrices.matrix_list(config)
            if config is not None and config.code is not None:
                result["code"] = {"paths": list(config.code.paths), "tags": list(config.code.tags)}
            return result

        return run(describe)

    @server.tool(annotations=READ_ONLY)
    def get_need(
        need_id: Annotated[str, Field(description="need の ID（例：SWR_012）")],
    ) -> dict[str, Any]:
        """need 1 件の詳細を返します。

        本文、プロジェクトのフィールド、出ているリンク（outgoing）と
        向かってくるリンク（incoming）、原稿の場所（source）を含みます。
        設定ファイルに [code] があれば、この need を参照しているコードの場所（code）も含みます。
        ID が分からないときは search_needs を使ってください。
        """
        return run(lambda store: query.get_need(store, need_id, code=load_optional_code()))

    @server.tool(annotations=READ_ONLY)
    def search_needs(
        need_type: Annotated[
            str | None,
            Field(description="型の名前で絞ります（例：swreq）。名前は describe_project で分かります"),
        ] = None,
        status: Annotated[
            str | None,
            Field(description="ステータスで絞ります（例：approved）"),
        ] = None,
        text: Annotated[
            str | None,
            Field(description="ID・タイトル・本文に含まれる文字で絞ります（大文字・小文字は区別しません）"),
        ] = None,
        where: Annotated[
            dict[str, str] | None,
            Field(
                description='フィールド名と値で絞ります（例：{"layer": "driver"}）。'
                "tags のようなリストは「その値を含むか」で見ます",
            ),
        ] = None,
        limit: Annotated[
            int, Field(description="返す件数の上限（1〜500）", ge=1, le=query.MAX_LIMIT)
        ] = query.DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        """条件に合う need の一覧（ID・型・タイトル・ステータス）を返します。

        条件はすべて「かつ」で組み合わせます。本文は返さないので、
        気になった ID は get_need で詳しく見てください。
        """
        return run(lambda store: query.search_needs(
            store, need_type=need_type, status=status, text=text, where=where, limit=limit,
        ))

    @server.tool(annotations=READ_ONLY)
    def trace(
        need_id: Annotated[str, Field(description="起点の need の ID")],
        direction: Annotated[
            Literal["up", "down", "both"],
            Field(description="up は上流（リンクの先）、down は下流（リンクの元）、both は両方"),
        ] = "both",
        link_types: Annotated[
            list[str] | None,
            Field(description="たどるリンクの名前（例：[\"refines\"]）。省略するとすべてのリンクをたどります"),
        ] = None,
        max_depth: Annotated[
            int, Field(description="たどる段数の上限（1〜10）", ge=1, le=query.MAX_DEPTH)
        ] = query.DEFAULT_DEPTH,
    ) -> dict[str, Any]:
        """リンクをたどって、上流・下流の need を列挙します。

        1 つの need の影響範囲（このシステム要件を変えたら、どの要件と検証ケースに波及するか）は
        direction="down"、要件の出どころを確かめるときは "up" を使います。
        いくつもの need の影響範囲をまとめて知りたいときは、impact を使ってください。
        """
        return run(lambda store: query.trace(
            store, need_id, direction=direction, link_types=link_types, max_depth=max_depth,
        ))

    @server.tool(annotations=READ_ONLY)
    def impact(
        need_ids: Annotated[
            list[str],
            Field(
                description='変更した（する）need の ID の一覧（例：["SYS_001", "SWR_003"]）。'
                "削除した need の ID も渡せます",
                min_length=1,
                max_length=query.MAX_LIMIT,
            ),
        ],
        link_types: Annotated[
            list[str] | None,
            Field(description="たどるリンクの名前。省略するとすべてのリンクをたどります"),
        ] = None,
        max_depth: Annotated[
            int,
            Field(
                description="たどる段数の上限（1〜10）。既定の 10 で最後までたどります",
                ge=1,
                le=query.MAX_DEPTH,
            ),
        ] = query.MAX_DEPTH,
    ) -> dict[str, Any]:
        """変更した need の ID をまとめて受け取り、影響を受ける下流の need を重複なく返します。

        PR のレビューや変更の計画で、「この変更で、どの要件・設計・検証ケースを見直すべきか」を
        調べるときに使います。結果の reached_from で、どの変更から影響を受けるかが分かります。
        削除した need の ID なら、まだその ID にリンクしている need を返します。
        設定ファイルに [code] があれば、関係するコードのファイル（code_files）も返します。
        """
        return run(lambda store: query.impact(
            store, need_ids, link_types=link_types, max_depth=max_depth, code=load_optional_code(),
        ))

    @server.tool(annotations=READ_ONLY)
    def status_report() -> dict[str, Any]:
        """プロジェクト全体の状況（件数とリンクの張られ具合）を返します。

        型ごと・ステータスごとの件数、型ごと・リンクごとの「リンクを出している数・
        受けている数」、リンク先が存在しない need を含みます。
        設定ファイルの [watch] に書いたもの（TBD などの注目するフィールドの一覧と、
        値の内訳）があれば、それも足します。
        """
        def report(store: NeedsStore) -> dict[str, Any]:
            result: dict[str, Any] = query.status_report(store)
            config: McpConfig | None = load_optional_config()
            if config is not None:
                result.update(rules.watch_report(store, config))
            return result

        return run(report)

    @server.tool(annotations=READ_ONLY)
    def check_rules(
        rule_id: Annotated[
            str | None,
            Field(description="この規則だけを調べます。省略すると、すべての規則を調べます"),
        ] = None,
        limit: Annotated[
            int,
            Field(description="規則ごとに返す違反の上限（1〜500）", ge=1, le=rules.MAX_VIOLATION_LIMIT),
        ] = rules.DEFAULT_VIOLATION_LIMIT,
    ) -> dict[str, Any]:
        """設定ファイル（sphinx-needs-mcp.toml）の網羅の規則を調べ、守れていない need と理由を返します。

        例：「承認済みのソフトウェア要件は、検証ケースから参照されていること」を守れていない要件。
        合否を決めるのはビルドです。これは、どこを直せばよいかを細かく調べるためのものです。
        規則の一覧は describe_project の rules で分かります。
        """
        def check(store: NeedsStore) -> dict[str, Any]:
            config: McpConfig | None = load_optional_config()
            if config is None:
                raise FileNotFoundError(
                    f"規則を書いた設定ファイルがありません。リポジトリのルートに {DEFAULT_CONFIG} を置くか、"
                    "--config で指定してください（書き方は README の「網羅の規則」にあります）。"
                )
            return rules.check_rules(store, config, rule_id=rule_id, limit=limit)

        return run(check)

    @server.tool(annotations=READ_ONLY)
    def check_matrices(
        matrix_id: Annotated[
            str | None,
            Field(description="この観点マトリクスだけを調べます。省略すると、すべてを調べます"),
        ] = None,
        limit: Annotated[
            int,
            Field(
                description="マトリクスごとに返す一覧（穴・埋まっていないセルなど）の上限（1〜500）",
                ge=1,
                le=matrices.MAX_MATRIX_LIMIT,
            ),
        ] = matrices.DEFAULT_MATRIX_LIMIT,
        grid: Annotated[
            bool,
            Field(
                description="true にすると、マス目ごとのセルの一覧（grid）も返します。"
                "表にして見せるときに使います",
            ),
        ] = False,
    ) -> dict[str, Any]:
        """設定ファイルの観点マトリクス（行 × 列の表）を調べ、空欄を返します。

        例：インタフェース × ガイドワードの表で、検証を考えていない組み合わせ。
        返すのは、セルの need が 1 つもない組み合わせ（holes）、セルはあるが検証ケースや理由で
        埋まっていないもの（unfilled）、どの組み合わせにも当てはまらないセル（misplaced）です。
        合否を決めるのはビルドです。これは、どこを埋めればよいかを調べるためのものです。
        観点マトリクスの一覧は describe_project の matrices で分かります。
        """
        def check(store: NeedsStore) -> dict[str, Any]:
            config: McpConfig | None = load_optional_config()
            if config is None:
                raise FileNotFoundError(
                    "観点マトリクスを書いた設定ファイルがありません。"
                    f"リポジトリのルートに {DEFAULT_CONFIG} を置くか、--config で指定してください"
                    "（書き方は README の「観点マトリクス」にあります）。"
                )
            return matrices.check_matrices(store, config, matrix_id=matrix_id, limit=limit, grid=grid)

        return run(check)

    @server.tool(annotations=READ_ONLY)
    def needs_in_code(
        path: Annotated[
            str | None,
            Field(
                description="ファイルかフォルダのパス（例：src/temp_sensor.c）。"
                "設定ファイルのあるフォルダからの相対パスです。省略すると全体のまとめを返します",
            ),
        ] = None,
    ) -> dict[str, Any]:
        """コードのタグ（@satisfies など）と need の対応を返します。

        path を指定すると、そのファイルのタグごとに、参照している need（ID・型・タイトル・ステータス）を
        返します。コードを直す前に、そのコードがどの要件や設計を満たすためのものかを確かめるときに使います。
        path を省略すると、型ごとにコードから参照されている need の数と、タグの書き間違いの候補を返します。
        need の側からコードの場所を知りたいときは、get_need の code を見てください。
        """
        def find(store: NeedsStore) -> dict[str, Any]:
            config: McpConfig | None = load_optional_config()
            if config is None or config.code is None:
                raise ConfigError(
                    "コードのタグを読む設定（[code]）がありません。"
                    f"設定ファイル（{DEFAULT_CONFIG}）に [code] を書いてください"
                    "（書き方は README の「コードからの逆引き」にあります）。"
                )
            return query.needs_in_code(store, scan_code(config.code), path=path)

        return run(find)

    return server


@contextlib.contextmanager
def _as_tool_error() -> Iterator[None]:
    """想定内の失敗を ToolError に変えて、メッセージを AI に届けます。

    ToolError 以外の例外が起きると、MCP の SDK はそれを「予期しない故障」として扱い、
    AI には「ツールの実行でエラーが起きた」としか伝えません（内部の情報を漏らさないためです）。
    「ID が見つからない」のような想定内の失敗は、理由と直し方を AI に伝えたいので、
    ここで ToolError に変えています。
    """
    try:
        yield
    except (
        query.NeedNotFoundError,
        UnknownNameError,
        FileNotFoundError,
        NeedsJsonError,
        SchemaError,
        ConfigError,
    ) as exc:
        raise ToolError(str(exc)) from exc


def _with_freshness(store: NeedsStore, result: dict[str, Any]) -> dict[str, Any]:
    """原稿が needs.json より新しければ、結果に警告を添えます。"""
    if store.stale_sources:
        result["warning"] = (
            "needs.json より新しい原稿があります（"
            + ", ".join(store.stale_sources)
            + "）。ドキュメントをビルドし直してから、もう一度問い合わせてください。"
        )
    return result


# -----------------------------------------------------------------------------
# コマンドとして起動したときの入口
# -----------------------------------------------------------------------------

def resolve_config_path(explicit: Path | None, default: Path = DEFAULT_CONFIG) -> Path | None:
    """使う設定ファイルを決めます。

    - ``--config`` で指定されていれば、それを使います。ファイルがなくてもそのまま返します。
      ツールを呼んだときに「見つからない」とはっきり知らせるためです
      （黙って無視すると、設定が効いていないことに気づけません）
    - 指定されていなければ、起動したフォルダに既定の名前のファイルがあるときだけ使います

    Args:
        explicit: ``--config`` で指定されたパスです（指定がなければ ``None``）。
        default: 既定の設定ファイルの名前です。

    Returns:
        使う設定ファイルのパスです。使わないときは ``None`` です。
    """
    if explicit is not None:
        return explicit
    return default if default.is_file() else None


def main(argv: list[str] | None = None) -> None:
    """コマンドラインの引数を読み、stdio でサーバーを起動します。

    Args:
        argv: コマンドラインの引数です。テストのとき以外は省略します（実際の引数を使います）。
    """
    parser = argparse.ArgumentParser(
        prog="sphinx-needs-mcp",
        description="sphinx-needs の needs.json を問い合わせる MCP サーバー",
    )
    parser.add_argument(
        "--needs-json", type=Path, default=DEFAULT_NEEDS_JSON,
        help=f"読み込む needs.json（既定: {DEFAULT_NEEDS_JSON}）",
    )
    parser.add_argument(
        "--ubproject", type=Path, default=None,
        help="ubproject.toml のパス。列挙値やリンクの呼び名を補います（省略可）",
    )
    parser.add_argument(
        "--docs-dir", type=Path, default=None,
        help="原稿のフォルダ。鮮度の確認と、原稿の場所の表示に使います"
             "（省略すると ubproject.toml のあるフォルダ）",
    )
    parser.add_argument(
        "--config", type=Path, default=None,
        help="網羅の規則などを書いた設定ファイル"
             f"（省略すると、起動したフォルダの {DEFAULT_CONFIG} があれば使います）",
    )
    args = parser.parse_args(argv)

    # 原稿のフォルダが指定されていなければ、ubproject.toml のあるフォルダを使います。
    # ubproject.toml はふつう conf.py と同じフォルダ（＝原稿のフォルダ）に置くからです。
    docs_dir: Path | None = args.docs_dir
    if docs_dir is None and args.ubproject is not None:
        docs_dir = args.ubproject.parent

    config_path: Path | None = resolve_config_path(args.config)

    # 標準出力は AI とのやり取り専用です。ログは必ず標準エラー出力へ出します。
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    log.info(
        "needs.json: %s / ubproject.toml: %s / docs: %s / config: %s",
        args.needs_json, args.ubproject, docs_dir, config_path,
    )

    # needs.json がまだなくても起動はします（ビルドの前に AI のアプリが起動することもあるため）。
    # その場合は、ツールを呼んだときに「ビルドしてください」というエラーを返します。
    server = build_server(
        args.needs_json, ubproject=args.ubproject, docs_dir=docs_dir, config_path=config_path,
    )
    server.run()  # 既定は stdio（標準入出力）でつなぎます


if __name__ == "__main__":
    main()
