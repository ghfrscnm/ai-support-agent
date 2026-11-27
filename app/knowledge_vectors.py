"""Index and retrieve public Softline FAQ answers using local BGE-M3."""

import argparse
import asyncio
import json
import math
import os

import asyncpg
import httpx

from .catalog import connect_catalog
from .knowledge import ARTICLES


EMBED_URL = "http://ollama:11434/api/embed"
ARTICLE_QUESTIONS = (
    "Как самостоятельно выписать счёт в корзине магазина?",
    "Как можно заплатить за покупку? Доступные способы оплаты для компании и частного лица.",
    "Где посмотреть состояние моей покупки? Как узнать, что происходит с заказом?",
    "Можно забрать товар самому? Курьер, пункты выдачи и физическая поставка.",
    "Когда придёт электронный ключ? Куда отправляют цифровую лицензию и где проверить срок?",
)


async def embed(texts):
    model = os.environ.get("EMBEDDING_MODEL", "").strip()
    if not model:
        raise RuntimeError("EMBEDDING_MODEL is not configured")
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=2), trust_env=False) as client:
        response = await client.post(
            EMBED_URL,
            json={
                "model": model, "input": texts, "keep_alive": 0,
                "options": {"num_ctx": 1024, "num_thread": 2},
            },
        )
        response.raise_for_status()
        vectors = response.json()["embeddings"]
    if len(vectors) != len(texts) or any(
        len(vector) != 1024 or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in vector)
        for vector in vectors
    ):
        raise ValueError("BGE-M3 returned invalid vectors")
    return vectors


async def index_articles(connection):
    articles = [
        (question, answer, source)
        for question, (_, answer, source) in zip(ARTICLE_QUESTIONS, ARTICLES, strict=True)
    ]
    vectors = await embed([f"{question}\n{answer}" for question, answer, _ in articles])
    async with connection.transaction():
        await connection.execute("""
            CREATE TABLE IF NOT EXISTS storefront_faq_vectors (
                id integer PRIMARY KEY, answer text NOT NULL, source text NOT NULL, embedding vector(1024) NOT NULL
            )
        """)
        await connection.execute("DELETE FROM storefront_faq_vectors")
        await connection.executemany("""
            INSERT INTO storefront_faq_vectors (id, answer, source, embedding)
            VALUES ($1, $2, $3, $4::text::vector)
        """, [
            (index, answer, source, json.dumps(vector))
            for index, ((_, answer, source), vector) in enumerate(zip(articles, vectors, strict=True))
        ])
    return len(articles)


async def semantic_knowledge_reply(connection, message):
    if not os.environ.get("EMBEDDING_MODEL"):
        return None
    try:
        vector, = await embed([message[:800]])
        ranked = await connection.fetch("""
            SELECT answer, source, 1 - (embedding <=> $1::text::vector) AS score
            FROM storefront_faq_vectors
            ORDER BY embedding <=> $1::text::vector
            LIMIT 2
        """, json.dumps(vector))
    except (httpx.HTTPError, asyncpg.UndefinedTableError, ValueError, KeyError, TypeError, RuntimeError):
        return None
    if not ranked or ranked[0]["score"] < .58:
        return None
    if len(ranked) > 1 and ranked[0]["score"] - ranked[1]["score"] < .04:
        return None
    result = ranked[0]
    return {"reply": f"{result['answer']}\nПодробнее в Softline: {result['source']}", "items": []}


async def run_index():
    connection = await connect_catalog()
    try:
        print("FAQ_INDEXED", await index_articles(connection))
    finally:
        await connection.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("index",))
    parser.parse_args()
    asyncio.run(run_index())
