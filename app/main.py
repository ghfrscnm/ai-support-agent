from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import asyncpg
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .catalog import connect_catalog, search_catalog
from .chat import reply_to_message

app = FastAPI(title="AI Support Agent")

@app.get("/")
def root():
    return {"status": "ok", "service": "ai-support-agent"}

@app.get("/health")
def health():
    return {"status": "healthy"}


@app.get("/chat", include_in_schema=False)
def chat_page():
    return FileResponse(Path(__file__).with_name("chat.html"), media_type="text/html")


@asynccontextmanager
async def catalog_connection():
    try:
        connection = await connect_catalog()
        try:
            yield connection
        finally:
            await connection.close()
    except (asyncpg.UndefinedTableError, asyncpg.PostgresConnectionError, OSError, RuntimeError):
        raise HTTPException(status_code=503, detail="Catalog is unavailable") from None


@app.get("/catalog/search")
async def catalog_search(
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=10, ge=1, le=50),
):
    async with catalog_connection() as connection:
        return {"items": await search_catalog(connection, q, limit)}


class ChatMessage(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[Annotated[str, Field(max_length=2000)]] = Field(
        default_factory=list, max_length=6
    )


@app.post("/chat")
async def chat(request: ChatMessage):
    async with catalog_connection() as connection:
        return await reply_to_message(connection, request.message, request.history)
