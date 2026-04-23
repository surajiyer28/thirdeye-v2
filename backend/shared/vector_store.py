"""ChromaDB vector store with user_id scoping.

Adapted from RecallAI's vector_store.py. The key addition in V2 is that every
vector carries user_id in its metadata and every search must include a
user_id filter in its where clause.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

import chromadb
from chromadb.api import ClientAPI

from backend.config import settings

logger = logging.getLogger(__name__)

CHROMA_COLLECTION_NAME = "thirdeye_memories"
EMBEDDING_DIM = 1408

_chroma_client: Optional[ClientAPI] = None


def get_chroma_client() -> ClientAPI:
    global _chroma_client
    if _chroma_client is None:
        ssl = settings.chroma_port == 443
        _chroma_client = chromadb.HttpClient(
            host=settings.chroma_host,
            port=settings.chroma_port,
            ssl=ssl,
        )
    return _chroma_client


def get_chroma_collection():
    client = get_chroma_client()
    return client.get_or_create_collection(
        name=CHROMA_COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )


def add_memory_vectors(
    memory_id: str,
    session_id: str,
    user_id: str,
    timestamp: datetime,
    text_embedding: list[float] | None = None,
    ocr_embeddings: list[list[float]] | None = None,
) -> int:
    """Store embeddings in ChromaDB, tagging every vector with user_id."""
    collection = get_chroma_collection()
    ids: list[str] = []
    embeddings: list[list[float]] = []
    metadatas: list[dict] = []

    ts_str = timestamp.isoformat() if timestamp else ""

    if text_embedding and any(v != 0.0 for v in text_embedding):
        ids.append(f"{memory_id}_text")
        embeddings.append(text_embedding)
        metadatas.append({
            "memory_id": memory_id,
            "session_id": session_id,
            "user_id": user_id,
            "modality": "text",
            "timestamp": ts_str,
        })

    if ocr_embeddings:
        for i, emb in enumerate(ocr_embeddings):
            if any(v != 0.0 for v in emb):
                ids.append(f"{memory_id}_ocr_{i}")
                embeddings.append(emb)
                metadatas.append({
                    "memory_id": memory_id,
                    "session_id": session_id,
                    "user_id": user_id,
                    "modality": "ocr",
                    "timestamp": ts_str,
                })

    if not ids:
        logger.warning("No valid embeddings to store for memory %s", memory_id)
        return 0

    collection.upsert(ids=ids, embeddings=embeddings, metadatas=metadatas)
    logger.info("Stored %d vectors for memory %s (user %s)", len(ids), memory_id, user_id)
    return len(ids)


def search_similar(
    query_embedding: list[float],
    user_id: str,
    top_k: int = 20,
    where: dict | None = None,
) -> list[dict]:
    """Search ChromaDB for nearest vectors, always filtered by user_id."""
    collection = get_chroma_collection()

    user_filter = {"user_id": user_id}
    if where:
        combined_where = {"$and": [user_filter, where]}
    else:
        combined_where = user_filter

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where=combined_where,
    )

    hits: list[dict] = []
    if results and results["ids"] and results["ids"][0]:
        for i, vec_id in enumerate(results["ids"][0]):
            meta = results["metadatas"][0][i] if results["metadatas"] else {}
            distance = results["distances"][0][i] if results["distances"] else 0.0
            hits.append({
                "vector_id": vec_id,
                "memory_id": meta.get("memory_id", ""),
                "session_id": meta.get("session_id", ""),
                "user_id": meta.get("user_id", ""),
                "modality": meta.get("modality", ""),
                "timestamp": meta.get("timestamp", ""),
                "distance": distance,
            })

    return hits


def delete_memory_vectors(memory_id: str, user_id: str) -> None:
    """Delete all vectors associated with a memory, scoped to the user."""
    collection = get_chroma_collection()
    try:
        collection.delete(where={"$and": [{"memory_id": memory_id}, {"user_id": user_id}]})
    except Exception as e:
        logger.error("Failed to delete vectors for memory %s: %s", memory_id, e)


def get_collection_count() -> int:
    collection = get_chroma_collection()
    return collection.count()
