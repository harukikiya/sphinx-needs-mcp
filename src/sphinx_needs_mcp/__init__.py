"""sphinx-needs-mcp：sphinx-needs の needs.json を、AI エージェントから問い合わせるための MCP サーバーです。

このパッケージは、役割ごとに次のモジュールに分かれています。

- ``schema.py``：プロジェクトごとの「need の型・リンク・フィールド」の定義を読み取ります
- ``store.py``：needs.json を読み込み、問い合わせに使いやすい形にまとめます
- ``query.py``：取得・検索・トレース・集計といった、問い合わせの中身です
- ``config.py``：設定ファイル（sphinx-needs-mcp.toml）の網羅の規則と注目するものを読みます
- ``rules.py``：網羅の規則を need に当てはめ、守れていないものと理由を返します
- ``server.py``：上の関数を MCP のツールとして公開する、薄い殻です

``server.py`` 以外は MCP に依存していません。
そのため、同じ関数をテストや CI のスクリプトから直接呼ぶこともできます。
"""

#: パッケージの版です。pyproject.toml の version と同じ値にしてください。
__version__ = "0.1.0"
