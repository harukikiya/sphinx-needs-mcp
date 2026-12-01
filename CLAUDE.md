# CLAUDE.md

このファイルは、Claude（Claude Code など）がこのリポジトリで作業するときの決まりごとです。

## このリポジトリについて

sphinx-needs の `needs.json` を AI エージェントから問い合わせるための MCP サーバーです。
もとは rp2040-temp-monitor の `scripts/needs_query.py` と `scripts/needs_mcp_server.py` で、
それを、どのプロジェクトでも使える形に作り直したものです。
まず frdm-mcxn947-can-node（Automotive SPICE の SWE 工程をエージェントで進めるプロジェクト）で使います。

## 役割の分担

- **Claude**：issue に沿って、コード・テスト・ドキュメントを書き、PR を出します
- **人（晴貴さん）**：PR をレビューし、マージします

Claude はマージしません。`main` へ直接 push もしません（空のリポジトリへの最初のコミットだけは例外でした）。

## 構成

```text
src/sphinx_needs_mcp/
├── schema.py   プロジェクトの型・リンク・フィールドを読み取る（needs.json と ubproject.toml）
├── store.py    needs.json を読み込み、NeedsStore にまとめる（鮮度の確認もここ）
├── config.py   設定ファイル（sphinx-needs-mcp.toml）の規則・[watch]・[code]・[[matrices]] を読み、書き方を確かめる
├── code.py     コードのタグ（@satisfies など）を読み、索引にまとめる（needs.json に依存しない）
├── query.py    取得・検索・トレース・影響範囲・集計・コードからの逆引きの中身（MCP に依存しない）
├── rules.py    規則を need に当てはめ、違反と理由を返す（MCP に依存しない）
├── matrices.py 観点マトリクスの穴・埋まっていないセル・置き場所のないセルを見つける（MCP に依存しない）
└── server.py   上の関数を MCP のツールとして公開する薄い殻と、コマンドの入口
tests/
├── fixtures/sample_project/docs/   テスト用の小さな sphinx-needs プロジェクトの原稿
├── fixtures/sample_project/src/, unittest/   テスト用の小さな C のコード（タグを読むテストに使う）
├── fixtures/sample_project/sphinx-needs-mcp.toml   テスト用の設定ファイル（規則・[watch]・[code]・観点マトリクス）
└── fixtures/needs-sphinx-needs-*.json   上の原稿をビルドして作った needs.json（版ごと）
scripts/make_fixtures.py       fixture を作り直すスクリプト
```

## 決まりごと

### コメント

- **初めて読む人にも分かるように、です・ます調で、優しく丁寧に書きます**
- 「何をしているか」だけでなく、「なぜそうするのか」を書きます
- 専門用語（MCP、needs.json、幅優先探索など）は、初めて出てくるところで説明します
- docstring は Google スタイル（`Args:` / `Returns:` / `Raises:`）で、日本語で書きます

### ツールの作り

- ツールはすべて読み取り専用にします（`READ_ONLY` の注釈を付けます）。書き込みをするツールを
  足したくなったら、先に issue で相談します
- 合否の判定はしません。判定は Sphinx のビルド（`needs_warnings`）に任せます
  （`check_rules` は「どの need が、なぜ守れていないか」を調べるためのものです）
- 設定ファイルの規則は、実行しなくても意味が分かる形（TOML の表）で書きます。
  Python の式を eval するような仕組みは入れません
- 想定内の失敗（ID がない、名前の間違いなど）は、理由と直し方が分かるメッセージにして
  `ToolError` で返します（`server.py` の `_as_tool_error`）
- **標準出力に print() しません。** stdio では標準出力が MCP のやり取り専用だからです。
  ログは標準エラー出力に出します

### テスト

- 変更には必ずテストを付けます。`uv run pytest` と `uv run ruff check` が通ってから push します
- fixture の needs.json は手で編集しません。`tests/fixtures/sample_project/` の原稿を直し、
  `scripts/make_fixtures.py` で作り直します（作り方はスクリプトの先頭に書いてあります）
- needs.json を使うテストは、fixture の版（8.0 と 9.3）の数だけ繰り返されます。どの版でも通るようにします

## Git / GitHub

- issue → ブランチ `feature/<issue 番号>-<内容>` → PR → 人が Squash and merge、の流れで進めます
- issue のタイトルは `[v1-N] 内容` の形にします（v1 の N 番目の作業）
- PR のタイトルは `[#<issue 番号>] 内容`、本文は `.github/pull_request_template.md` に従います
- コミットメッセージは日本語で、1 行目の末尾に `(#<issue 番号>)` を付けます
- GitHub の操作は REST API（`gh api`）で行います（この環境では GraphQL が使えないため）
