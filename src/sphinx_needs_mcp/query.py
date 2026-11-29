"""問い合わせの中身（取得・検索・トレース・集計）をまとめたモジュールです。

このモジュールの関数は、どれも ``NeedsStore`` を受け取って、JSON にそのまま変換できる
辞書を返します。MCP には依存していないので、テストや CI のスクリプトからも直接呼べます。

返す内容を小さく保つ工夫
------------------------
needs.json の need 1 件には、sphinx-needs が内部で使うフィールドが数十個入っています。
それをそのまま AI に渡すと、読む量（トークン）が増えるうえに、大事な情報が埋もれてしまいます。
そこで、ここでは次のように絞り込んでから返します。

- 一覧では、ID・型・タイトル・ステータスだけを返します（要約）
- 詳細では、それに本文、プロジェクトのフィールド、リンク、原稿の場所を足します
- 値が空（``None``・空文字・空のリスト）のものは省きます
"""
from __future__ import annotations

import difflib
from collections import Counter
from typing import Any, Literal

from sphinx_needs_mcp.schema import FieldInfo, LinkType, require_name
from sphinx_needs_mcp.store import NeedsStore, source_of

# -----------------------------------------------------------------------------
# 定数
# -----------------------------------------------------------------------------

#: 一覧（要約）で返すフィールドです。量を抑えるため、最小限にしています。
SUMMARY_FIELDS: tuple[str, ...] = ("id", "type", "title", "status")

#: 検索の上限件数の、既定値と最大値です。
DEFAULT_LIMIT: int = 50
MAX_LIMIT: int = 500

#: トレースでたどる段数の、既定値と最大値です。
DEFAULT_DEPTH: int = 3
MAX_DEPTH: int = 10

#: describe_project で、列挙値が分からないフィールドについて見本として返す値の数です。
SAMPLE_VALUES: int = 10

Direction = Literal["up", "down", "both"]


class NeedNotFoundError(LookupError):
    """指定した ID の need が needs.json にないときのエラーです。"""


# -----------------------------------------------------------------------------
# プロジェクトの概要
# -----------------------------------------------------------------------------

def describe_project(store: NeedsStore) -> dict[str, Any]:
    """プロジェクトにどんな型・リンク・フィールドがあるかをまとめて返します。

    この MCP はプロジェクトごとの定義を決め打ちしていないので、AI は最初にこれを呼んで、
    「どの型の名前で検索すればよいか」「どのリンクをたどればよいか」を知ることができます。

    Args:
        store: 読み込んだ needs.json です。

    Returns:
        プロジェクト名、出力日時、件数、型・リンク・フィールドの一覧です。
    """
    needs: list[dict[str, Any]] = list(store.needs.values())
    type_counts: Counter[str] = Counter(str(n.get("type", "")) for n in needs)

    types: list[dict[str, Any]] = [
        _without_empty({
            "name": t.name,
            "title": t.title,
            "prefix": t.prefix,
            "count": type_counts.get(t.name, 0),
        })
        for t in sorted(store.schema.types.values(), key=lambda t: t.name)
    ]

    links: list[dict[str, Any]] = []
    for link in sorted(store.schema.links.values(), key=lambda link: link.name):
        # count は「このリンクが何本あるか」です（need 1 件が 2 件を指していれば 2 本）。
        count: int = sum(len(n.get(link.name) or []) for n in needs)
        if link.builtin and count == 0:
            continue  # sphinx-needs の組み込みのリンクで、使われていないものは省きます
        links.append({
            "name": link.name,
            "outgoing": link.outgoing,
            "incoming": link.incoming,
            "count": count,
        })

    fields: list[dict[str, Any]] = [
        _describe_field(field, needs)
        for field in sorted(store.schema.fields.values(), key=lambda f: f.name)
    ]

    return {
        "project": store.project,
        "built_at": store.built_at,
        "generator": store.generator,
        "total": len(needs),
        "schema_sources": list(store.schema.sources),
        "types": types,
        "links": links,
        "fields": fields,
    }


def _describe_field(field: FieldInfo, needs: list[dict[str, Any]]) -> dict[str, Any]:
    """フィールド 1 つ分の説明を作ります。

    列挙値（取り得る値の一覧）が分かっていればそれを返します。
    分からなければ、実際に使われている値を見本としていくつか返します。
    """
    described: dict[str, Any] = {"name": field.name, "description": field.description}
    if field.enum is not None:
        described["enum"] = list(field.enum)
    else:
        used: set[str] = {
            str(n[field.name]) for n in needs if not is_empty(n.get(field.name))
        }
        if used:
            described["values"] = sorted(used)[:SAMPLE_VALUES]
    return _without_empty(described)


# -----------------------------------------------------------------------------
# 1 件の詳細
# -----------------------------------------------------------------------------

def get_need(store: NeedsStore, need_id: str) -> dict[str, Any]:
    """need 1 件の詳細を返します。

    Args:
        store: 読み込んだ needs.json です。
        need_id: need の ID です（例：``"SWR_012"``）。大文字・小文字の違いは気にしません。

    Returns:
        要約のフィールドに加えて、次を含む辞書です。

        - ``type_title``：型の表示名
        - ``content``：本文
        - ``fields``：プロジェクトのフィールドのうち、値が入っているもの
        - ``links``：``outgoing``（この need から出ているリンク）と
          ``incoming``（この need に向かってくるリンク）。どちらも「リンク名 → ID の一覧」です
        - ``source``：原稿の場所（「ファイル:行」）
        - ``dead_links``：リンク先が存在しない ID（あるときだけ）

    Raises:
        NeedNotFoundError: ID が見つからないとき。綴りが近い ID を添えます。
    """
    need: dict[str, Any] = _find(store, need_id)

    detail: dict[str, Any] = summarize(need)
    detail["type_title"] = _type_title(store, need)
    detail["tags"] = need.get("tags")
    detail["content"] = need.get("content")
    detail["fields"] = {
        name: need[name]
        for name in store.schema.fields
        if name != "status" and not is_empty(need.get(name))
    }
    detail["links"] = _without_empty({
        "outgoing": _outgoing(store, need),
        "incoming": _incoming(store, need),
    })
    detail["source"] = source_of(store, need)
    detail["dead_links"] = _dead_links(store, need)
    return _without_empty(detail)


# -----------------------------------------------------------------------------
# 検索
# -----------------------------------------------------------------------------

def search_needs(
    store: NeedsStore,
    need_type: str | None = None,
    status: str | None = None,
    text: str | None = None,
    where: dict[str, str] | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """条件に合う need の一覧（要約）を、ID の順に返します。

    条件はすべて「かつ（AND）」で組み合わせます。条件を何も付けなければ全件が対象です。

    Args:
        store: 読み込んだ needs.json です。
        need_type: 型の名前で絞ります（例：``"swreq"``）。
        status: ステータスで絞ります（例：``"approved"``）。
        text: ID・タイトル・本文に含まれる文字で絞ります（大文字・小文字は区別しません）。
        where: フィールド名 → 値 で絞ります（例：``{"layer": "driver"}``）。
            ``tags`` のようにリストのフィールドは、「その値を含むか」で判定します。
        limit: 返す件数の上限です（1〜500）。

    Returns:
        ``count``（条件に合った件数）、``needs``（要約の一覧）、
        ``truncated``（上限で切ったかどうか）です。

    Raises:
        UnknownNameError: 型・フィールドの名前や、ステータスの値がプロジェクトにないとき。
    """
    # --- 先に条件の名前を確かめます -----------------------------------------------
    # 名前を間違えると「0 件」という結果だけが返り、間違いに気づきにくいからです。
    if need_type is not None:
        require_name("need の型", need_type, store.schema.types)
    if status is not None:
        status_field: FieldInfo | None = store.schema.fields.get("status")
        if status_field is not None and status_field.enum is not None:
            require_name("ステータス", status, status_field.enum)
    conditions: dict[str, str] = dict(where or {})
    for field_name in conditions:
        require_name("フィールド", field_name, [*store.schema.fields, "tags"])

    keyword: str | None = text.lower() if text else None
    limit = _clamp(limit, 1, MAX_LIMIT)

    # --- 1 件ずつ条件に合うかを見ていきます -----------------------------------------
    hits: list[dict[str, Any]] = []
    for need_id in sorted(store.needs):
        need: dict[str, Any] = store.needs[need_id]
        if need_type is not None and need.get("type") != need_type:
            continue
        if status is not None and need.get("status") != status:
            continue
        if not all(matches_value(need.get(name), value) for name, value in conditions.items()):
            continue
        if keyword is not None and keyword not in _haystack(need):
            continue
        hits.append(summarize(need))

    return {"count": len(hits), "needs": hits[:limit], "truncated": len(hits) > limit}


def matches_value(actual: Any, expected: str) -> bool:
    """フィールドの値が、指定した値と一致するかを判定します。

    rules.py（規則の select）でも同じ判定を使うので、公開しています。
    """
    if isinstance(actual, list):
        # tags のようなリストは「含まれているか」で見ます。
        return expected in [str(item) for item in actual]
    return actual is not None and str(actual) == expected


def _haystack(need: dict[str, Any]) -> str:
    """文字で検索するときの対象（ID・タイトル・本文をつないだもの）を作ります。"""
    return " ".join(str(need.get(f) or "") for f in ("id", "title", "content")).lower()


# -----------------------------------------------------------------------------
# トレース
# -----------------------------------------------------------------------------

def trace(
    store: NeedsStore,
    need_id: str,
    direction: Direction = "both",
    link_types: list[str] | None = None,
    max_depth: int = DEFAULT_DEPTH,
) -> dict[str, Any]:
    """リンクをたどって、上流・下流の need を列挙します。

    上流（up）は、この need から出ているリンクの先です。
    たとえば検証ケース → ソフトウェア要件 → システム要件 の向きです。
    下流（down）は、この need に向かってくるリンクの元です。こちらは逆向きで、
    「このシステム要件を変えたら、どの要件と検証ケースに影響するか」を調べるときに使います。

    Args:
        store: 読み込んだ needs.json です。
        need_id: 起点の ID です。
        direction: ``"up"``（上流）、``"down"``（下流）、``"both"``（両方）のどれかです。
        link_types: たどるリンクの名前です。省略すると、すべてのリンクをたどります。
        max_depth: たどる段数の上限です（1〜10）。

    Returns:
        ``root``（起点の要約）と、``upstream`` / ``downstream`` の一覧です。
        一覧の各要素は、要約に ``via``（たどったリンク）、``from``（たどる元の ID）、
        ``depth``（起点から何段目か）を足したものです。

    Raises:
        NeedNotFoundError: 起点の ID が見つからないとき。
        UnknownNameError: リンクの名前がプロジェクトにないとき。
    """
    root: dict[str, Any] = _find(store, need_id)
    links: list[LinkType] = _select_links(store, link_types)
    depth: int = _clamp(max_depth, 1, MAX_DEPTH)

    result: dict[str, Any] = {"root": summarize(root)}
    if direction in ("up", "both"):
        # 上流：need の「refines」などのフィールドに書かれた先へ進みます。
        up_fields = [(link.name, link.name) for link in links]
        result["upstream"] = _walk(store, root["id"], up_fields, depth)
    if direction in ("down", "both"):
        # 下流：sphinx-needs が作った逆リンク「refines_back」などをたどります。
        # via には、分かりやすいように元のリンク名（refines）を入れます。
        down_fields = [(link.back_field, link.name) for link in links]
        result["downstream"] = _walk(store, root["id"], down_fields, depth)
    return result


def _select_links(store: NeedsStore, names: list[str] | None) -> list[LinkType]:
    """たどるリンクを選びます。名前が指定されていれば、存在するかも確かめます。"""
    if names is None:
        return list(store.schema.links.values())
    return [
        store.schema.links[require_name("リンク", name, store.schema.links)] for name in names
    ]


def _walk(
    store: NeedsStore,
    start: str,
    fields: list[tuple[str, str]],
    max_depth: int,
) -> list[dict[str, Any]]:
    """幅優先探索（近いものから順に調べる方法）で、リンクをたどります。

    1 段目（起点から直接つながっているもの）をすべて調べてから、2 段目に進みます。
    一度見つけた need は二度と数えないので、リンクが輪になっていても止まります。

    Args:
        store: 読み込んだ needs.json です。
        start: 起点の ID です。
        fields: （たどるフィールド名, 結果に書くリンク名）の組の一覧です。
        max_depth: たどる段数の上限です。

    Returns:
        見つかった need の一覧です（近い順）。
    """
    seen: set[str] = {start}
    frontier: list[str] = [start]  # いま調べている段の need
    found: list[dict[str, Any]] = []
    for depth in range(1, max_depth + 1):
        next_frontier: list[str] = []  # 次の段で調べる need
        for current in frontier:
            for field_name, via in fields:
                for target in store.needs[current].get(field_name) or []:
                    if target in seen or target not in store.needs:
                        continue  # 見つけ済み、またはリンク先が存在しない（dead link）
                    seen.add(target)
                    next_frontier.append(target)
                    found.append({
                        **summarize(store.needs[target]),
                        "via": via,
                        "from": current,
                        "depth": depth,
                    })
        if not next_frontier:
            break  # これ以上たどれる先がないので、早めに終わります
        frontier = next_frontier
    return found


# -----------------------------------------------------------------------------
# 全体の状況
# -----------------------------------------------------------------------------

def status_report(store: NeedsStore) -> dict[str, Any]:
    """プロジェクト全体の状況をまとめて返します。

    ここで返すのは「数」です。どの need が規則に違反しているかを細かく調べる機能は、
    別の issue（網羅の規則）で追加します。

    Args:
        store: 読み込んだ needs.json です。

    Returns:
        次を含む辞書です。

        - ``counts``：型ごと・ステータスごとの件数（ステータスがない need は ``"unset"``）
        - ``link_coverage``：型ごと・リンクごとに、そのリンクを「出している need の数」
          （``outgoing``）と「受けている need の数」（``incoming``）、その型の件数（``of``）。
          たとえば ``swreq`` の ``verifies`` で ``incoming`` が ``of`` より少なければ、
          検証ケースから参照されていないソフトウェア要件がある、と分かります
        - ``dead_links``：リンク先が存在しない need（ID → 存在しないリンク先）
    """
    needs: list[dict[str, Any]] = [store.needs[k] for k in sorted(store.needs)]

    # --- 型ごと・ステータスごとの件数 ----------------------------------------------
    counts: dict[str, dict[str, int]] = {}
    for need in needs:
        by_status: dict[str, int] = counts.setdefault(str(need.get("type", "")), {})
        status: str = str(need.get("status") or "unset")
        by_status[status] = by_status.get(status, 0) + 1

    # --- リンクの張られ具合 --------------------------------------------------------
    # 1 本も使われていないリンクは表に出しても意味がないので、使われているものだけ見ます。
    used_links: list[LinkType] = [
        link for link in store.schema.links.values()
        if any(n.get(link.name) for n in needs)
    ]
    coverage: dict[str, dict[str, dict[str, int]]] = {}
    for type_name, by_status in counts.items():
        of_type: list[dict[str, Any]] = [n for n in needs if n.get("type") == type_name]
        per_link: dict[str, dict[str, int]] = {}
        for link in used_links:
            outgoing: int = sum(1 for n in of_type if n.get(link.name))
            incoming: int = sum(1 for n in of_type if n.get(link.back_field))
            if outgoing or incoming:
                per_link[link.name] = {
                    "outgoing": outgoing,
                    "incoming": incoming,
                    "of": sum(by_status.values()),
                }
        if per_link:
            coverage[type_name] = per_link

    dead: dict[str, list[str]] = {}
    for need in needs:
        missing: list[str] = _dead_links(store, need)
        if missing:
            dead[str(need["id"])] = missing

    return _without_empty({
        "project": store.project,
        "built_at": store.built_at,
        "total": len(needs),
        "counts": counts,
        "link_coverage": coverage,
        "dead_links": dead,
    })


# -----------------------------------------------------------------------------
# 小さな関数（名前が _ で始まるものはこのモジュールの中だけで使います）
# -----------------------------------------------------------------------------

def _find(store: NeedsStore, need_id: str) -> dict[str, Any]:
    """ID で need を探します。見つからなければ、綴りが近い ID を添えてエラーにします。

    まずそのままの綴りで探し、なければ大文字・小文字を区別せずに探します。
    （AI が ``swr_001`` のように小文字で尋ねてくることがあるためです）
    """
    key: str = need_id.strip()
    if key in store.needs:
        return store.needs[key]
    by_folded: dict[str, str] = {k.casefold(): k for k in store.needs}
    if key.casefold() in by_folded:
        return store.needs[by_folded[key.casefold()]]
    close: list[str] = difflib.get_close_matches(key.upper(), list(store.needs), n=3, cutoff=0.6)
    hint: str = f"近い ID: {', '.join(close)}" if close else "ID の綴りを確かめてください"
    raise NeedNotFoundError(f"{need_id} は needs.json にありません。{hint}")


def summarize(need: dict[str, Any]) -> dict[str, Any]:
    """一覧で使う要約（ID・型・タイトル・ステータス）を作ります。

    rules.py（違反の一覧）でも同じ形にそろえたいので、公開しています。
    """
    return _without_empty({field: need.get(field) for field in SUMMARY_FIELDS})


def _type_title(store: NeedsStore, need: dict[str, Any]) -> str | None:
    """need の型の表示名を返します（ubproject.toml の title があれば、それを優先します）。"""
    need_type = store.schema.types.get(str(need.get("type", "")))
    return need_type.title if need_type else need.get("type_name")


def _outgoing(store: NeedsStore, need: dict[str, Any]) -> dict[str, list[str]]:
    """この need から出ているリンクを「リンク名 → 行き先の ID」で返します。"""
    return {
        link.name: list(need[link.name])
        for link in store.schema.links.values()
        if need.get(link.name)
    }


def _incoming(store: NeedsStore, need: dict[str, Any]) -> dict[str, list[str]]:
    """この need に向かってくるリンクを「リンク名 → 出どころの ID」で返します。"""
    return {
        link.name: list(need[link.back_field])
        for link in store.schema.links.values()
        if need.get(link.back_field)
    }


def _dead_links(store: NeedsStore, need: dict[str, Any]) -> list[str]:
    """リンク先が存在しない ID を返します。

    sphinx-needs では ``REQ_1.part`` のように「need の一部分」を指すこともできます。
    その場合は ``.`` より前（need 本体の ID）があれば、存在するものとみなします。
    """
    missing: list[str] = []
    for link in store.schema.links.values():
        for target in need.get(link.name) or []:
            if str(target).split(".", 1)[0] not in store.needs:
                missing.append(str(target))
    return missing


def is_empty(value: Any) -> bool:
    """値が「空」かどうかを判定します（None・空文字・空のリスト・空の辞書）。

    「空」の考え方がモジュールごとにずれないよう、rules.py からもこれを使います。
    """
    return value is None or value == "" or value == [] or value == {}


def _without_empty(data: dict[str, Any]) -> dict[str, Any]:
    """辞書から、値が空の項目を取り除きます。"""
    return {key: value for key, value in data.items() if not is_empty(value)}


def _clamp(value: int, low: int, high: int) -> int:
    """値を low 以上 high 以下に収めます。"""
    return max(low, min(high, value))
