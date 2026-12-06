from functools import lru_cache
import os

import chromadb
from chromadb.config import Settings
from sentence_transformers import SentenceTransformer


@lru_cache(maxsize=1)
def get_model():
    return SentenceTransformer("all-MiniLM-L6-v2")


@lru_cache(maxsize=1)
def get_collection():
    client = chromadb.PersistentClient(path=os.getenv("CHROMA_PATH", "chroma_db"),
                                       settings=Settings(anonymized_telemetry=False))
    return client.get_or_create_collection("knowledge_base")


def owner_filter(file_id, user_id):
    return {"$and": [{"fileId": file_id}, {"user_id": user_id}]}


def store_chunks(file_id, user_id, chunks):
    embeddings = get_model().encode(chunks).tolist()
    get_collection().add(
        documents=chunks, embeddings=embeddings,
        ids=[f"{file_id}_{index}" for index in range(len(chunks))],
        metadatas=[{"fileId": file_id, "user_id": user_id} for _ in chunks],
    )


def delete_chunks(file_id, user_id):
    get_collection().delete(where=owner_filter(file_id, user_id))


def retrieve_chunks(file_id, user_id, query, top_k):
    results = get_collection().query(
        query_embeddings=get_model().encode([query]).tolist(),
        n_results=top_k, where=owner_filter(file_id, user_id),
    )
    documents = results.get("documents")
    return documents[0] if documents else []
