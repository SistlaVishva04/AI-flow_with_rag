import uuid

from fastapi import HTTPException
from sqlalchemy import select

from db.database import SessionLocal
from db.models import ChatLog, Workflow

# -------- SAVE CHAT ----------
def save_chat(user_id: str, workflow_id: str, query: str, answer: str):
    with SessionLocal() as db:
        workflow_id_for_user = db.scalar(
            select(Workflow.id)
            .where(Workflow.id == workflow_id, Workflow.user_id == user_id)
            .with_for_update(read=True)
        )
        if workflow_id_for_user is None:
            raise HTTPException(status_code=404, detail="Workflow not found")

        log = ChatLog(
            id=str(uuid.uuid4()),
            user_id=user_id,
            workflow_id=workflow_id_for_user,
            query=query,
            answer=answer,
        )
        db.add(log)
        db.commit()
        db.refresh(log)
        return log


# -------- GET CHAT HISTORY ----------
def get_chat_history(user_id: str, workflow_id: str):
    db = SessionLocal()

    logs = (
        db.query(ChatLog)
        .filter(
            ChatLog.user_id == user_id,
            ChatLog.workflow_id == workflow_id
        )
        .order_by(ChatLog.created_at.asc())
        .all()
    )

    db.close()
    return logs
