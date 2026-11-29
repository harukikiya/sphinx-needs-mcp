"""``python -m sphinx_needs_mcp`` で起動したときの入口です。

``sphinx-needs-mcp`` コマンドと同じ動きをします。
（コマンドがパスに入っていない環境でも起動できるように用意しています）
"""
from sphinx_needs_mcp.server import main

main()
