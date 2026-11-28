"""sphinx-needs-mcp：sphinx-needs の needs.json を、AI エージェントから問い合わせるための MCP サーバーです。

このパッケージは、役割ごとに4つのモジュールに分かれています。

- ``schema.py``：プロジェクトごとの「need の型・リンク・フィールド」の定義を読み取ります
- ``store.py``：needs.json を読み込み、問い合わせに使いやすい形にまとめます
- ``query.py``：取得・検索・トレース・集計といった、問い合わせの中身です
- ``server.py``：query.py の関数を MCP のツールとして公開する、薄い殻です

``query.py`` までは MCP に依存していません。
そのため、同じ関数をテストや CI のスクリプトから直接呼ぶこともできます。
"""

#: パッケージの版です。pyproject.toml の version と同じ値にしてください。
__version__ = "0.1.0"
