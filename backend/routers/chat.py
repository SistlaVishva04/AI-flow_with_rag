from fastapi import APIRouter, Depends
from services.chat_service import save_chat, get_chat_history
from dependencies import get_current_user_id

router = APIRouter()

# -------- SAVE CHAT ----------
@router.post("/save")
def save_chat_api(payload: dict, user_id: str = Depends(get_current_user_id)):
    return save_chat(
        user_id,
        payload["workflow_id"],
        payload["query"],
        payload["answer"]
    )

# -------- GET CHAT HISTORY ----------
@router.get("/{workflow_id}")
def get_chat_api(workflow_id: str, user_id: str = Depends(get_current_user_id)):
    return get_chat_history(
        user_id,
        workflow_id
    )
