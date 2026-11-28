# テスト用の小さな sphinx-needs プロジェクトの設定です。
#
# このプロジェクトをビルドして出てきた needs.json を、テストの入力（fixture）として使います。
# 作り直すときは、リポジトリのルートで次を実行してください。
#
#     uv run --group fixtures python scripts/make_fixtures.py
#
# need の型・フィールド・リンクの定義は、同じフォルダの ubproject.toml に書いてあります。
# （sphinx-needs は needs_from_toml で指定した TOML ファイルから設定を読めます）

project = "サンプル温度ノード"
language = "ja"

extensions = [
    "myst_parser",  # Markdown（MyST）で原稿を書くための拡張です
    "sphinx_needs",  # 要件などを「need」として管理する拡張です
]

# need の定義は TOML ファイルにまとめています。
needs_from_toml = "ubproject.toml"

# needs.json を出力します。html ビルドでも、needs ビルダー（-b needs）でも出ます。
needs_build_json = True
