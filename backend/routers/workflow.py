from fastapi import APIRouter, UploadFile, File, Depends
import fitz

from models.workflow_models import WorkflowRequest
from services.orchestrator import run_workflow
from utils.chunker import chunk_text
from services.document_service import create_document, delete_document
from services.workflow_service import save_workflow, list_workflows, get_workflow

from dependencies import get_current_user_id

router = APIRouter()

# ---------------- EXECUTE WORKFLOW ----------------
@router.post("/execute")
def execute_workflow(req: WorkflowRequest, user_id: str = Depends(get_current_user_id)):
    return run_workflow(req.nodes, req.edges, req.query, user_id)


# ---------------- UPLOAD PDF ----------------
@router.post("/upload")
async def upload_pdf(
    file: UploadFile = File(...),
    user_id: str = Depends(get_current_user_id)
):
    content = await file.read()
    with fitz.open(stream=content, filetype="pdf") as pdf:
        text = "".join(page.get_text() for page in pdf)
    chunks = chunk_text(text, 500, 50)
    file_id = create_document(file.filename, user_id, chunks)

    return {
        "fileId": file_id,
        "fileName": file.filename,
        "chunksStored": len(chunks)
    }


@router.delete("/documents/{file_id}", status_code=204)
def delete_document_api(file_id: str, user_id: str = Depends(get_current_user_id)):
    delete_document(file_id, user_id)


# ---------------- SAVE WORKFLOW ----------------
@router.post("/save")
def save_workflow_api(payload: dict, user_id: str = Depends(get_current_user_id)):
    return save_workflow(
        user_id,
        payload["name"],
        payload["data"]
    )


# ---------------- LIST WORKFLOWS ----------------
@router.get("/list")
def list_workflow_api(user_id: str = Depends(get_current_user_id)):
    return list_workflows(user_id)


# ---------------- GET WORKFLOW ----------------
@router.get("/{wf_id}")
def get_workflow_api(wf_id: str, user_id: str = Depends(get_current_user_id)):
    return get_workflow(user_id, wf_id)
