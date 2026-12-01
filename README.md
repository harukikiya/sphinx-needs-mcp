# sphinx-needs-mcp

sphinx-needs が出力する `needs.json` を読み、要件・設計・検証ケースなどの need を、
AI エージェント（Claude Code など）から取得・検索・トレースできるようにする MCP サーバーです。

> sphinx-needs の開発元（useblocks）とは関係のない、非公式のツールです。

## 何ができるか

ツールはすべて読み取り専用で、ファイルを書き換えません。

| ツール | できること |
| --- | --- |
| `describe_project` | プロジェクトにどんな need の型・リンク・フィールドがあるかを返します。最初にこれを呼びます |
| `get_need` | need 1 件の詳細（本文、フィールド、出ているリンクと向かってくるリンク、原稿の場所）を返します。設定ファイルに `[code]` があれば、その need を参照しているコードの場所も返します |
| `search_needs` | 型・ステータス・フィールドの値・文字で絞り込んだ一覧を返します |
| `trace` | リンクをたどって、上流（リンクの先）と下流（リンクの元）の need を返します |
| `impact` | 変更した need の ID をまとめて受け取り、影響を受ける下流の need と、関係するコードのファイルを重複なく返します（[変更の影響範囲](#変更の影響範囲impact)） |
| `status_report` | 型ごと・ステータスごとの件数と、リンクの張られ具合を返します。設定ファイルの `[watch]` に書いたもの（TBD の一覧など）も足します |
| `check_rules` | 設定ファイルに書いた網羅の規則を調べ、守れていない need と理由を返します（[網羅の規則](#網羅の規則check_rules)） |
| `check_matrices` | 設定ファイルに書いた観点マトリクス（行 × 列の表）を調べ、セルの need がない組み合わせや、埋まっていないセルを返します（[観点マトリクス](#観点マトリクスcheck_matrices)） |
| `needs_in_code` | コードのタグ（`@satisfies SWR_001` など）と need の対応を返します（[コードからの逆引き](#コードからの逆引きneeds_in_code)） |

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
| `--config` | 網羅の規則・注目するもの・コードのタグの読み方を書いた設定ファイル | 起動したフォルダの `sphinx-needs-mcp.toml`（あれば） |

パスは、サーバーを起動したフォルダ（ふつうはリポジトリのルート）からの相対パスで書けます。
設定ファイルをリポジトリのルートに `sphinx-needs-mcp.toml` という名前で置けば、`--config` は要りません。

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
- 設定ファイルに `[code]` があれば、コードの場所（`code`）も付きます（[コードからの逆引き](#コードからの逆引きneeds_in_code)）

## 変更の影響範囲（impact）

変更した（これから変更する）need の ID をまとめて渡すと、影響を受ける下流の need を、重複なく返します。
PR のレビューで「この変更で、どの要件・設計・検証ケースを見直すべきか」を調べるときに使います。
`trace` を ID ごとに呼んで、結果を手でまとめる代わりになります。

サンプルプロジェクトで `["SYS_001", "SYS_002"]` を渡したときの結果です
（`impacted` の 6 件のうち 2 件、`code_files` の 5 件のうち 2 件だけを載せています）。

```json
{
  "changed": [
    {"id": "SYS_001", "type": "sysreq", "title": "温度を一定の周期で測る", "status": "approved"},
    {"id": "SYS_002", "type": "sysreq", "title": "温度を CAN で送る", "status": "approved"}
  ],
  "total": 6,
  "counts": {"swreq": 4, "swverif": 2},
  "impacted": [
    {
      "id": "SWR_003", "type": "swreq", "title": "温度を CAN フレームに詰める", "status": "draft",
      "via": "refines", "from": "SYS_002", "depth": 1, "reached_from": ["SYS_002"]
    },
    {
      "id": "SWV_002", "type": "swverif", "title": "CAN フレームの中身を確かめる", "status": "draft",
      "via": "verifies", "from": "SWR_001", "depth": 2, "reached_from": ["SYS_001", "SYS_002"]
    }
  ],
  "code_files": [
    {"path": "src/can_frame.c", "needs": ["SWR_001", "SWR_003"]},
    {"path": "src/old_protocol.c", "needs": ["SWR_004"]}
  ]
}
```

- `depth`・`via`・`from` は `trace` と同じ意味です（何段目か、たどったリンク、1 つ手前の need）
- `reached_from` は、変更した ID のうち、どれからたどり着いたかです。
  SWV_002 は SWR_001 と SWR_003 の両方を検証しているので、SYS_001 からも SYS_002 からも届きます
- 同じ need に、いくつもの道で届くときは、いちばん近い道を残します。変更した need 自身は `impacted` に入れません
- 削除した need の ID も渡せます。`needs.json` にはもうないので `not_found` に入り、
  まだその ID にリンクしている need（リンク切れ）を、影響を受けるものとして集めます
- 影響を見落とさないように、既定では上限の 10 段までたどります。`link_types` と `max_depth` で絞れます
- `code_files` は、設定ファイルに `[code]` があるときだけ付きます。削除した ID をまだ参照しているコードも入ります

## 網羅の規則（check_rules）

設定ファイル（`sphinx-needs-mcp.toml`）に、「この need は、このようにつながっていること」という規則を書けます。
`check_rules` は規則を 1 つずつ調べ、守れていない need と、その理由を返します。

```toml
[[rules]]
id = "swreq-is-verified"
description = "廃止していないソフトウェア要件は、検証ケースから参照されていること"
select = { type = "swreq", exclude_status = "obsolete" }
require = { incoming = "verifies", linked_type = "swverif" }

[[rules]]
id = "approved-has-no-structural-tbd"
description = "承認済みの need に、構造的 TBD（tbd_items）を残さないこと"
select = { status = "approved" }
require = { field = "tbd_items", empty = true }

[watch]
# 値が入っていたら、status_report の watched に一覧で出すフィールドです
fields = ["tbd_items", "open_params"]

# 型ごとに、フィールドの値の内訳（件数）を status_report の breakdowns に出します
[[watch.breakdowns]]
type = "swverif"
field = "environment"
```

規則 1 つは、`select`（どの need に当てはめるか）と `require`（何を満たすべきか）の組です。

### select：規則を当てはめる need

書いた条件はすべて「かつ」で組み合わせます。何も書かなければ全件が対象です。
値は文字列 1 つでも、文字列のリスト（どれか 1 つに当てはまればよい）でも書けます。

| キー | 意味 | 例 |
| --- | --- | --- |
| `type` | need の型 | `type = "swreq"` |
| `status` | ステータス | `status = ["draft", "approved"]` |
| `exclude_status` | 外すステータス | `exclude_status = "obsolete"` |
| `where` | フィールドの値（`tags` は「含むか」で見ます） | `where = { layer = "driver" }` |

### require：満たすべき条件

次のうち、どれか 1 つだけを書きます。

| 書き方 | 意味 |
| --- | --- |
| `incoming = "verifies"` | そのリンクで、ほかの need から参照されていること |
| `outgoing = "refines"` | そのリンクで、ほかの need を参照していること |
| `field = "rationale"` | そのフィールドに値が入っていること |
| `field = "tbd_items", empty = true` | そのフィールドが空であること |
| `code = "satisfies"` | コードのそのタグ（`@satisfies`）から参照されていること（[`[code]`](#コードからの逆引きneeds_in_code) が必要です） |

`incoming` と `outgoing` には、次を足せます。

- `min = 2`：最低限必要な本数（既定は 1）
- `linked_type = "swverif"`：相手の need の型を限る（違う型からのリンクは数えません）

リンク先が存在しないリンク（dead link）は、つながっているとは数えません。

`code` には `min`（最低限必要なタグの数。既定は 1）を足せます。同じ ID を関数の宣言（`.h`）と
定義（`.c`）の両方に書いていれば、2 と数えます。rp2040-temp-monitor の `metadata_lint.py` の XR01
（どのコードからも参照されていない要件）は、この条件で書けます。

```toml
[[rules]]
id = "approved-swreq-is-implemented"
description = "承認済みのソフトウェア要件は、コードの @satisfies から参照されていること"
select = { type = "swreq", status = "approved" }
require = { code = "satisfies" }
```

条件を並べて「どれか 1 つを満たせばよい」とするときは、`any_of` を使います。
「検証ケースがあるか、検証しない理由が書いてあればよい」のような決まりに使えます。
どれも満たしていなければ、すべての理由を並べて返します。

```toml
[[rules]]
id = "swreq-is-verified-or-explained"
description = "ソフトウェア要件は、検証ケースから参照されているか、検証しない理由が書いてあること"
select = { type = "swreq", exclude_status = "obsolete" }
require = { any_of = [
    { incoming = "verifies", linked_type = "swverif" },
    { field = "rationale" },
]}
```

表を並べただけの書き方（`require = [{ ... }, { ... }]`）は使えません。
「全部」と「どれか 1 つ」のどちらの意味か、読む人によって分かれてしまうためです。

### 結果の例

```json
{
  "id": "swreq-is-verified",
  "description": "廃止していないソフトウェア要件は、検証ケースから参照されていること",
  "checked": 3,
  "passed": false,
  "violation_count": 1,
  "violations": [
    {
      "id": "SWR_002",
      "type": "swreq",
      "title": "測定の周期を守る",
      "status": "approved",
      "reason": "swverif からの verifies で参照されていません（1 件以上必要です）"
    }
  ]
}
```

対象の need が 0 件だった規則には `note` が付きます。合格と言うより、`select` の書き間違いが疑われるためです。

### ビルドの needs_warnings との関係

合否を決めるのは、これまでどおりビルドの `needs_warnings` です。`check_rules` は、
「どの need が、なぜ守れていないか」を調べたり、承認より前（draft のうち）に手当てが必要なものを
見つけたりするために使います。

`needs_warnings` は Python の式で書くので、MCP サーバーの中でそのまま実行（eval）するのは安全ではありません。
そのため、規則はこの設定ファイルに、実行しなくても意味が分かる形で書くようにしています。

rp2040-temp-monitor の `status_report` にあった集計（検証ケースのない SWR、TBD の一覧、検証環境ごとの件数）を
この形で書き直した例が、`tests/fixtures/sample_project/sphinx-needs-mcp.toml` にあります。

## 観点マトリクス（check_matrices）

観点マトリクスは、「行 × 列」のすべての組み合わせについて、検証を考えたかを確かめるための表です。
SWE.5（ソフトウェア結合テスト）の検証設計では、たとえば「インタフェース × ガイドワード
（なし・過大・過小・遅すぎ……）」や「状態 × イベント」の表を作ります。

表の 1 マス（セル）を need にしておくと、「このマスは検証ケースで確かめる」
「このマスは起こり得ないので確かめない（理由つき）」を、ほかの need と同じようにトレースできます。
`check_matrices` は表全体を組み立てて、次の 3 つを返します。3 つとも 0 件なら、`complete` が `true` になります。

| 返すもの | 意味 |
| --- | --- |
| `holes`（穴） | セルの need が 1 つもない組み合わせです。考え忘れの可能性があります |
| `unfilled`（埋まっていないセル） | セルの need はあるのに、`filled` の条件を満たしていないものです |
| `misplaced`（置き場所のないセル） | セルとして選んだのに、どの組み合わせにも当てはまらない need です（行へのリンクがない、列の値の書き間違いなど） |

### [[matrices]] の書き方

```toml
[[matrices]]
id = "interface-x-guideword"
description = "インタフェース × ガイドワード（SWE.5 の観点）"
rows = { select = { type = "swif", exclude_status = "obsolete" }, link = "concerns" }
columns = { field = "guideword" }
cells = { type = "swvp" }
filled = { any_of = [
    { incoming = "verifies", linked_type = "swtest" },
    { field = "rationale" },
]}
```

この例では、セル（`swvp`）を次のように書きます。行のインタフェースを `concerns` のリンクで、
列のガイドワードを `guideword` のフィールドで指します。検証ケース（`swtest`）から `verifies` で
参照されるか、確かめない理由（`rationale`）を書けば、そのマスは埋まります。

````markdown
```{swvp} 温度値の受け渡しが遅すぎる
:id: SWVP_001
:concerns: SWIF_001
:guideword: late

周期より遅れて値を受け取ったとき、古い値を送ってしまわないか。
```
````

| キー | 意味 |
| --- | --- |
| `rows`・`columns` | 行と列です（下の「軸の書き方」のどちらかで書きます） |
| `cells` | セルにする need の選び方です（規則の `select` と同じ書き方です） |
| `filled` | セルが埋まっているとみなす条件です（規則の `require` と同じ書き方で、`any_of` も使えます）。省略すると、セルがあるだけで埋まっているとみなします |

軸（行や列）は、need の集まりか、フィールドの値のどちらかで作ります。

| 書き方 | 軸の中身 | セルからの指し方 |
| --- | --- | --- |
| `{ select = { ... }, link = "concerns" }` | 選んだ need（ID の順） | セルの `concerns` のリンクで指す |
| `{ field = "guideword" }` | ubproject.toml でそのフィールドに決めた取り得る値（enum）。enum の順 | セルの `guideword` に値を書く |
| `{ field = "environment", values = ["host", "target"] }` | 書いた値（書いた順） | セルの `environment` に値を書く |

- 1 つのセルが、いくつもの行や列を指してもかまいません（指したマスのすべてに置きます）
- 検証ケース自身をセルにすることもできます。サンプルプロジェクトの設定ファイルにある「要件 × 検証環境」の表では、
  検証ケース（`swverif`）が `verifies` で要件を、`environment` で環境を指しています。
  `filled` は書いていないので、検証ケースがあれば、そのマスは埋まっているとみなします
- セルが指した先が 1 つも軸に入っていなければ、`misplaced` として知らせます。
  この表のセルではない need まで `cells` で選ぶと、そのたびに知らせることになるので、
  `cells` の `where` などで、この表のセルだけを選んでください

### 結果の例

サンプルプロジェクトの「要件 × 検証環境」を、`grid = true` で調べた結果です。

```json
{
  "id": "swreq-x-environment",
  "description": "ソフトウェア要件は、ホストと実機の両方で検証すること",
  "rows": ["SWR_001", "SWR_002", "SWR_003"],
  "columns": ["host", "target"],
  "combinations": 6,
  "filled": 3,
  "complete": false,
  "hole_count": 3,
  "holes": {"SWR_002": ["host", "target"], "SWR_003": ["target"]},
  "unfilled_count": 0,
  "unfilled": [],
  "misplaced_count": 0,
  "misplaced": [],
  "grid": {
    "SWR_001": {"host": ["SWV_002"], "target": ["SWV_001"]},
    "SWR_002": {"host": [], "target": []},
    "SWR_003": {"host": ["SWV_002"], "target": []}
  }
}
```

- `holes` は「行 → その行で穴になっている列」の形です
- `unfilled` と `misplaced` には、セルの要約と理由（`reason`）が入ります。`unfilled` には、セルを置いた行と列も入ります
- `grid` は、マス目ごとのセルの一覧です。表にして人に見せるときに使います（`grid = true` のときだけ返します）

### ビルドとの関係

`unfilled` の判定は need 1 件ずつでできるので、ビルドの `needs_warnings` でも書けます。
一方、`holes`（セルの need がない組み合わせ）は表全体を見ないと分からないので、`needs_warnings` では見つけられません。
穴もビルドで止めたいときは、プロジェクトの側で、ビルドのあとに `sphinx_needs_mcp.matrices.check_matrices` を
呼ぶ仕組みを用意してください（このモジュールは MCP に依存していないので、スクリプトから直接呼べます）。

## コードからの逆引き（needs_in_code）

コードのコメントに書いた「このコードは、どの need を満たすためのものか」という印（トレースタグ）を読みます。

```c
/**
 * @brief 温度センサーから、温度の生値を読みます。
 * @satisfies SWR_001
 */
int32_t temp_sensor_read_raw(void);
```

設定ファイルに `[code]` を書くと、次のことができるようになります。

- `get_need` の結果に、その need を参照しているコードの場所（`code`）が付きます
- `needs_in_code` で、ファイルごとに「どの need を満たすためのコードか」を引けます
- `impact` の結果に、関係するコードのファイル（`code_files`）が付きます
- 網羅の規則で、「コードのタグから参照されていること」（`require = { code = "satisfies" }`）を確かめられます

### [code] の書き方

```toml
[code]
paths = ["src", "test/unit"]            # 読むフォルダやファイル（必ず書きます）
extensions = [".c", ".h"]               # 読む拡張子（省略すると .c と .h）
tags = ["satisfies", "verifies"]        # 読むタグの名前（省略すると satisfies だけ）
id_pattern = "[A-Z][A-Z0-9_]*_[0-9]+"   # ID の形（正規表現。省略すると、この形）
```

- `paths` は、設定ファイルのあるフォルダからの相対パスです。結果に出るファイルのパスも、同じフォルダからの相対パスです
- `.` で始まるフォルダ（`.git` など）の中は読みません。`paths` に書いたものが見つからなくてもエラーにはせず、
  `needs_in_code` の `missing_paths` で知らせます（まだフォルダを作っていない段階もあるためです）
- `tags` に名前を並べると、タグの名前ごとに分けて数えます（例：製品のコードは `@satisfies`、テストのコードは `@verifies`）
- sphinx-needs が自動で付ける ID（`R_F4722` など）を使っているときは、`id_pattern = "[A-Z0-9_]{5,}"` のように変えてください
- タグは、ツールが呼ばれるたびにコードから読みます。ドキュメントをビルドし直さなくても、すぐに反映されます

### タグの書き方

| 書き方 | 読み取る ID |
| --- | --- |
| `@satisfies SWR_001` | SWR_001 |
| `\satisfies SWR_001`（Doxygen の `\` の形） | SWR_001 |
| `@satisfies SWR_001, SWR_002` | SWR_001 と SWR_002 |
| `@satisfies SWR_001 SWR_002 の初期化` | SWR_001 と SWR_002（ID の形でない語から先は、説明とみなします） |
| `@satisfies{SWR_001}`、`@satisfies {SWR_001, SWR_002}` | 中かっこの中の ID |

- タグは 1 行に書きます。rp2040-temp-monitor の `metadata_lint.py` と同じ書き方（`@satisfies SWR_001` と
  `@satisfies{SWR_001}`）は、そのまま読めます
- タグのすぐあとの語と、`,` のあとの語が ID の形でなければ（`swr_001`、`SWR-001` など）、書き間違いの候補として知らせます
- 文の中で名前を挙げただけのもの（「タグ（@satisfies）を使う」など）は、タグとして読みません。
  タグとして読むのは、行の始め・空白・コメントの記号（`/ * ! < # ; -`）のすぐあとに書かれ、
  うしろに空白か `{` が続く（または行が終わる）ものだけです

### 結果の例

`needs_in_code` を `path` なしで呼ぶと、全体のまとめを返します（サンプルプロジェクトより）。

```json
{
  "paths": ["src", "unittest"],
  "files": 5,
  "tags": 8,
  "needs_with_code": {
    "swreq": {"satisfies": 3, "verifies": 1, "of": 4},
    "swverif": {"satisfies": 0, "verifies": 0, "of": 2},
    "sysreq": {"satisfies": 0, "verifies": 0, "of": 3}
  },
  "problems": [
    {"location": "src/old_protocol.c:17", "problem": "needs.json にない ID です: SWR_999"},
    {"location": "src/old_protocol.c:18", "problem": "ID の形になっていません: swr_003（SWR_003 のことかもしれません）"},
    {"location": "src/old_protocol.c:19", "problem": "@satisfies のあとに ID がありません"}
  ]
}
```

- `needs_with_code` は、型ごとに「タグから参照されている need の数」（タグの名前ごと）と、その型の件数（`of`）です
- `problems` は、タグの書き間違いの候補です。rp2040-temp-monitor の `metadata_lint.py` の SRC01
  （タグの ID が needs.json にあるか）にあたります

`path` にファイルを指定すると（例：`"src/can_frame.c"`）、そのファイルのタグごとに、参照している need の要約を返します。
フォルダを指定すると、その下のファイルのタグをまとめて返します。

```json
{
  "path": "src/can_frame.c",
  "files": ["src/can_frame.c"],
  "tags": [
    {
      "location": "src/can_frame.c:13",
      "tag": "satisfies",
      "needs": [
        {"id": "SWR_001", "type": "swreq", "title": "温度センサを読む", "status": "approved"},
        {"id": "SWR_003", "type": "swreq", "title": "温度を CAN フレームに詰める", "status": "draft"}
      ]
    }
  ]
}
```

need の側からは、`get_need` の `code` で、タグの名前ごとの場所が分かります。

```json
"code": {
  "satisfies": ["src/can_frame.c:13", "src/temp_sensor.c:11", "src/temp_sensor.h:14"],
  "verifies": ["unittest/test_temp_sensor.c:12"]
}
```

## 設計の方針

- **読み取り専用です。** 合否の判定は、これまでどおり Sphinx のビルド（`needs_warnings` と `-W`）に
  任せます。この MCP は、AI が調べるための道具にとどめます
- **呼ばれるたびに `needs.json`・設定ファイル・コードを読み直します。** ビルドし直した結果や、直した規則やコードが、すぐに反映されます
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
サンプルプロジェクトには、コードのタグを確かめるための小さな C のファイル（`src/` と `unittest/`）もあります。

## ライセンス

BSD-3-Clause です。詳しくは [LICENSE](LICENSE) を見てください。
