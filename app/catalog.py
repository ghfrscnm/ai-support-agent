"""Import the Softline YML feed into PostgreSQL and search product cards."""

import argparse
import asyncio
from contextlib import contextmanager
from itertools import islice
import json
import os
from pathlib import Path
import re
from xml.etree import ElementTree
from zipfile import ZipFile

import asyncpg


async def connect_catalog():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not configured")
    return await asyncpg.connect(
        url.replace("postgresql+asyncpg://", "postgresql://", 1),
        timeout=5,
    )


@contextmanager
def open_feed(path):
    if path.suffix.lower() != ".zip":
        with path.open("rb") as stream:
            yield stream
        return

    with ZipFile(path) as archive:
        feeds = [name for name in archive.namelist() if name.lower().endswith(".xml")]
        if len(feeds) != 1:
            raise ValueError("Expected exactly one XML feed in the ZIP archive")
        with archive.open(feeds[0]) as stream:
            yield stream


def iter_offers(stream):
    """Keep all offer fields, including repeated parameters and delivery metadata."""
    stack = []
    categories = {}
    for event, element in ElementTree.iterparse(stream, events=("start", "end")):
        if event == "start":
            stack.append(element)
            continue

        stack.pop()
        parent = stack[-1] if stack else None
        if element.tag == "category" and parent is not None and parent.tag == "categories":
            categories[element.get("id")] = (element.text or "").strip()
            parent.remove(element)
        if element.tag == "offer" and parent is not None and parent.tag == "offers":
            fields = {}
            for child in element:
                value = (child.text or "").strip()
                if child.attrib or len(child):
                    value = {
                        "value": value,
                        "attributes": dict(child.attrib),
                        "children": [
                            ElementTree.tostring(nested, encoding="unicode").strip()
                            for nested in child
                        ],
                    }
                fields.setdefault(child.tag, []).append(value)

            offer_id = element.attrib["id"]
            name = element.findtext("name", "").strip()
            category = categories.get(element.findtext("categoryId"), "")
            searchable = " ".join(
                [category] + [part.strip() for part in element.itertext() if part.strip()]
            )
            card = {"attributes": dict(element.attrib), "category": category, "fields": fields}
            parent.remove(element)
            yield offer_id, name, searchable, json.dumps(card, ensure_ascii=False)


async def import_catalog(connection, path):
    with open_feed(path) as feed:
        return await _replace_catalog(connection, iter_offers(feed))


async def _replace_catalog(connection, offers):
    offers = iter(offers)
    batch = list(islice(offers, 500))
    if not batch:
        raise ValueError("The feed contains no offers")

    async with connection.transaction():
        await connection.execute("SELECT pg_advisory_xact_lock(72415720)")
        await connection.execute("""
            CREATE TABLE IF NOT EXISTS softline_catalog_offers (
                offer_id text PRIMARY KEY,
                name text NOT NULL,
                search_text text NOT NULL,
                card jsonb NOT NULL
            )
        """)
        await connection.execute("""
            CREATE TEMP TABLE softline_catalog_import
            (LIKE softline_catalog_offers INCLUDING INDEXES) ON COMMIT DROP
        """)
        count = 0
        while batch:
            offer_ids, names, search_texts, cards = zip(*batch)
            await connection.execute("""
                INSERT INTO softline_catalog_import
                SELECT * FROM unnest($1::text[], $2::text[], $3::text[], $4::jsonb[])
            """, offer_ids, names, search_texts, cards)
            count += len(batch)
            batch = list(islice(offers, 500))

        await connection.execute("DELETE FROM softline_catalog_offers")
        await connection.execute("""
            INSERT INTO softline_catalog_offers SELECT * FROM softline_catalog_import
        """)
        await connection.execute("""
            CREATE INDEX IF NOT EXISTS softline_catalog_search_idx
            ON softline_catalog_offers USING gin (to_tsvector('simple', search_text))
        """)
        await connection.execute("ANALYZE softline_catalog_offers")
    return count


async def search_catalog(connection, query, limit=10):
    terms = re.findall(r"[^\W_]+", query.casefold())
    if not terms:
        return []
    rows = await connection.fetch("""
            WITH query AS (SELECT plainto_tsquery('simple', $1) AS terms)
            SELECT offer_id, name, card
            FROM softline_catalog_offers CROSS JOIN query
            WHERE to_tsvector('simple', search_text) @@ query.terms
            ORDER BY (to_tsvector('simple', name) @@ query.terms) DESC,
                     ts_rank(to_tsvector('simple', search_text), query.terms) DESC,
                     offer_id
            LIMIT $2
        """, " ".join(terms), max(1, min(limit, 50)))
    return [
        {"offer_id": offer_id, "name": name, **json.loads(card)}
        for offer_id, name, card in rows
    ]


async def get_catalog_offer(connection, offer_id):
    row = await connection.fetchrow(
        "SELECT name, card FROM softline_catalog_offers WHERE offer_id = $1", offer_id
    )
    if row is None:
        return None
    return {"offer_id": offer_id, "name": row["name"], **json.loads(row["card"])}


async def related_offers(connection, card):
    group = card["attributes"].get("group_id")
    if not group:
        return [card]
    rows = await connection.fetch("""
        SELECT offer_id, name, card
        FROM softline_catalog_offers
        WHERE card->'attributes'->>'group_id' = $1
          AND card->>'category' = $2
          AND card->'fields'->'vendor'->>0 = $3
        ORDER BY offer_id LIMIT 50
    """, group, card.get("category", ""), card["fields"].get("vendor", [""])[0])
    return [
        {"offer_id": offer_id, "name": name, **json.loads(raw)}
        for offer_id, name, raw in rows
    ] or [card]


async def list_catalog_categories(connection, limit=8):
    rows = await connection.fetch("""
        SELECT card->>'category' AS name
        FROM softline_catalog_offers
        WHERE card->'attributes'->>'available' = 'true'
          AND COALESCE(card->>'category', '') <> ''
        GROUP BY card->>'category'
        ORDER BY count(*) DESC, card->>'category'
        LIMIT $1
    """, limit)
    return [row["name"] for row in rows]


async def category_examples(connection, category, limit=3):
    rows = await connection.fetch("""
        SELECT offer_id, name, card
        FROM (
            SELECT DISTINCT ON (COALESCE(card->'fields'->'vendor'->>0, name))
                offer_id, name, card
            FROM softline_catalog_offers
            WHERE card->>'category' = $1 AND card->'attributes'->>'available' = 'true'
            ORDER BY COALESCE(card->'fields'->'vendor'->>0, name),
                     (name ~* 'обновлен|продлен'), length(name), name, offer_id
        ) AS examples
        ORDER BY length(name), name, offer_id
        LIMIT $2
    """, category, limit)
    return [
        {"offer_id": offer_id, "name": name, **json.loads(card)}
        for offer_id, name, card in rows
    ]


async def run_command(args):
    connection = await connect_catalog()
    try:
        if args.command == "import":
            print(await import_catalog(connection, args.feed))
        else:
            results = await search_catalog(connection, args.query, args.limit)
            print(json.dumps(results, ensure_ascii=False))
    finally:
        await connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import", help="Replace the catalog from a ZIP or XML")
    importer.add_argument("feed", type=Path)
    searcher = commands.add_parser("search", help="Search imported cards")
    searcher.add_argument("query")
    searcher.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()

    asyncio.run(run_command(args))


if __name__ == "__main__":
    main()
