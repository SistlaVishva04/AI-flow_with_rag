from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from db.database import SessionLocal
from db.models import Document
from services import vector_service


def owned_document(file_id, user_id, states):
    return select(Document).where(
        Document.id == file_id, Document.user_id == user_id, Document.state.in_(states)
    )


def purge_document(file_id, user_id, states):
    # Keep the SQL marker until Chroma acknowledges the scoped deletion.
    with SessionLocal.begin() as db:
        row = db.scalar(owned_document(file_id, user_id, states).with_for_update())
        if row is not None:
            vector_service.delete_chunks(file_id, user_id)
            db.delete(row)


def create_document(filename, user_id, chunks):
    if not chunks:
        raise HTTPException(422, "Document has no extractable text")
    file_id = str(uuid4())
    try:
        with SessionLocal.begin() as db:
            db.add(Document(id=file_id, filename=filename, user_id=user_id, state="pending"))
        with SessionLocal.begin() as db:
            row = db.scalars(owned_document(file_id, user_id, ["pending"]).with_for_update()).one()
            vector_service.store_chunks(file_id, user_id, chunks)
            row.state = "ready"
    except Exception:
        try:
            # A lost commit acknowledgment may mean the document is already ready.
            with SessionLocal.begin() as db:
                committed = db.scalar(owned_document(file_id, user_id, ["ready"]))
                if committed is not None:
                    return file_id
            purge_document(file_id, user_id, ["pending"])
        except Exception:
            # The pending row is the durable record for an explicit cleanup retry.
            raise HTTPException(503, "Document cleanup pending") from None
        raise HTTPException(503, "Document upload unavailable") from None
    return file_id


def retrieve_document(file_id, user_id, query, top_k):
    if not isinstance(file_id, str):
        raise HTTPException(404, "Document not found")
    with SessionLocal.begin() as db:
        row = db.scalar(owned_document(file_id, user_id, ["ready"]).with_for_update(read=True))
        if row is None:
            raise HTTPException(404, "Document not found")
        texts = vector_service.retrieve_chunks(file_id, user_id, query, top_k)
        return [{"text": text, "source": row.filename} for text in texts] or None


def delete_document(file_id, user_id):
    try:
        with SessionLocal.begin() as db:
            row = db.scalar(owned_document(file_id, user_id, ["pending", "ready", "deleting"]).with_for_update())
            if row is None:
                raise HTTPException(404, "Document not found")
            row.state = "deleting"
        purge_document(file_id, user_id, ["deleting"])
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Document deletion unavailable") from None
