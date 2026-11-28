# sphinx-needs-mcp

sphinx-needs が出力する `needs.json` を読み、要件・設計・検証ケースなどの need を、
AI エージェント（Claude Code など）から取得・検索・トレースできるようにする MCP サーバーです。

> sphinx-needs の開発元（useblocks）とは関係のない、非公式のツールです。

## 何ができるか

ツールはすべて読み取り専用で、ファイルを書き換えません。

| ツール | できること |
| --- | --- |
| `describe_project` | プロジェクトにどんな need の型・リンク・フィールドがあるかを返します。最初にこれを呼びます |
| `get_need` | need 1 件の詳細（本文、フィールド、出ているリンクと向かってくるリンク、原稿の場所）を返します |
| `search_needs` | 型・ステータス・フィールドの値・文字で絞り込んだ一覧を返します |
| `trace` | リンクをたどって、上流（リンクの先）と下流（リンクの元）の need を返します |
| `status_report` | 型ごと・ステータスごとの件数と、リンクの張られ具合を返します |

need の型やリンクの名前はコードに決め打ちしていません。`needs.json` に入っているスキーマ
（`needs_schema`）から読み取るので、どのプロジェクトでもそのまま使えます。
`ubproject.toml` を渡すと、取り得る値の一覧（列挙値）やリンクの向きの呼び名も補います。

## 使う前に：needs.json を作る

sphinx-needs のドキュメントをビルドすると `needs.json` ができます。次のどちらかで作れます。

- `conf.py`（または `ubproject.toml`）で `needs_build_json = True` を設定して、ふつうにビルドする
- needs ビルダーを使う：`sphinx-build -b needs docs _build/needs`

原稿を直したら、ビルドし直してから問い合わせてください。
`--docs-dir` を指定しておくと、原稿が `needs.json` より新しいときに、結果へ警告（`warning`）が付きます。

動作を確かめている sphinx-needs の版は **8.0** と **9.3** です。

## Claude Code に登録する

リポジトリのルートに `.mcp.json` を置きます。`uvx` が、このリポジトリから直接インストールして起動します。

```json
{
  "mcpServers": {
    "needs": {
      "type": "stdio",
      "command": "uvx",
      "args": [
        "--from", "git+https://github.com/harukikiya/sphinx-needs-mcp",
        "sphinx-needs-mcp",
        "--needs-json", "_build/html/needs.json",
        "--ubproject", "docs/ubproject.toml"
      ]
    }
  }
}
```

コマンドで登録することもできます。

```bash
claude mcp add needs -- uvx --from git+https://github.com/harukikiya/sphinx-needs-mcp \
    sphinx-needs-mcp --needs-json _build/html/needs.json --ubproject docs/ubproject.toml
```

版を固定したいときは、URL の後ろに `@<タグかコミット>` を付けてください。

### 引数

| 引数 | 意味 | 既定 |
| --- | --- | --- |
| `--needs-json` | 読み込む `needs.json` | `_build/html/needs.json` |
| `--ubproject` | `ubproject.toml`。列挙値やリンクの呼び名を補います | なし（なくても動きます） |
| `--docs-dir` | 原稿のフォルダ。鮮度の確認と、原稿の場所の表示に使います | `ubproject.toml` のあるフォルダ |

パスは、サーバーを起動したフォルダ（ふつうはリポジトリのルート）からの相対パスで書けます。

## 返す内容の例

`get_need` で `SWR_001` を引いたときの結果です（テスト用のサンプルプロジェクトより）。

```json
{
  "id": "SWR_001",
  "type": "swreq",
  "title": "温度センサを読む",
  "status": "approved",
  "type_title": "ソフトウェア要件",
  "tags": ["sensor"],
  "content": "センサドライバは、温度センサから温度の生値を読み出すこと。",
  "fields": {"layer": "driver"},
  "links": {
    "outgoing": {"refines": ["SYS_001"]},
    "incoming": {"verifies": ["SWV_001", "SWV_002"]}
  },
  "source": "docs/software.md:3"
}
```

- `links.outgoing` は、この need から出ているリンクです（SWR_001 は SYS_001 を refines している）
- `links.incoming` は、この need に向かってくるリンクです（SWV_001 と SWV_002 が SWR_001 を verifies している）
- 値が空のフィールドは省きます

## 設計の方針

- **読み取り専用です。** 合否の判定は、これまでどおり Sphinx のビルド（`needs_warnings` と `-W`）に
  任せます。この MCP は、AI が調べるための道具にとどめます
- **呼ばれるたびに `needs.json` を読み直します。** ビルドし直した結果が、すぐに反映されます
- **名前を間違えたら、候補を添えてエラーにします。** 「0 件」とだけ返すと、間違いに気づきにくいためです

## 開発

[uv](https://docs.astral.sh/uv/) を使います。

```bash
uv sync --group dev        # 開発用の環境を作る
uv run pytest              # テスト
uv run ruff check          # lint
```

テスト用の `needs.json`（`tests/fixtures/needs-sphinx-needs-*.json`）は、手で書かずに、
小さなサンプルプロジェクト（`tests/fixtures/sample_project/`）を本物の sphinx-needs でビルドして作ります。
作り直し方は `scripts/make_fixtures.py` の先頭に書いてあります。

## ライセンス

BSD-3-Clause です。詳しくは [LICENSE](LICENSE) を見てください。
