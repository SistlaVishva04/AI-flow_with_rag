"""Document lifecycle API tests with isolated SQL, Chroma and deterministic embeddings."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import chromadb
from chromadb.config import Settings
import fitz
import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


class DocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        backend = str(Path(__file__).resolve().parents[1])
        model = Mock()
        model.encode.side_effect = lambda texts: np.array([[1., 0.] for _ in texts])
        stubs = {
            "sentence_transformers": SimpleNamespace(SentenceTransformer=lambda name: model),
            "supabase_client": SimpleNamespace(supabase=Mock()),
            "services.llm_service": SimpleNamespace(call_llm=Mock()),
        }
        with patch.dict(os.environ, DATABASE_URL="sqlite://"), patch.dict(sys.modules, stubs), patch.object(sys, "path", [backend, *sys.path]):
            from dependencies import get_current_user_id
            from routers.workflow import router
            from db.models import Base, Document
            from services import vector_service
            from services import document_service
        cls.documents = document_service
        cls.vector = vector_service
        cls.Document = Document
        cls.base = Base
        app = FastAPI()
        app.include_router(router, prefix="/workflow")
        cls.identity = Mock(return_value="alice")
        app.dependency_overrides[get_current_user_id] = lambda: cls.identity()
        cls.api = TestClient(app, raise_server_exceptions=False)
        cls.addClassCleanup(cls.api.close)
        cls.chroma = chromadb.EphemeralClient(settings=Settings(anonymized_telemetry=False))

    def setUp(self):
        self.identity.return_value = "alice"
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        self.base.metadata.create_all(engine)
        self.sessions = sessionmaker(bind=engine)
        self.collection = self.chroma.create_collection("task3_" + self._testMethodName)
        self.addCleanup(self.chroma.delete_collection, self.collection.name)
        self.enter_patch(patch.object(self.vector, "get_collection", return_value=self.collection))
        self.enter_patch(patch.object(self.documents, "SessionLocal", self.sessions))

    def enter_patch(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def upload(self):
        with fitz.open() as pdf:
            pdf.new_page().insert_text((50, 50), "owned text")
            content = pdf.tobytes()
        return self.api.post("/workflow/upload", files={"file": ("owned.pdf", content, "application/pdf")})

    def execute(self, file_id):
        config = {"fileId": file_id, "fileName": "spoof.pdf", "user_id": "alice"}
        nodes = [{"id": key, "type": kind, "position": {}, "data": {"config": config}}
                 for key, kind in (("kb", "knowledgeBase"), ("out", "output"))]
        return self.api.post("/workflow/execute", json={"nodes": nodes, "edges": [
            {"id": "edge", "source": "kb", "target": "out"}], "query": "hello"})

    def test_owner_lifecycle_and_foreign_access(self):
        upload = self.upload()
        self.assertEqual(upload.status_code, 200)
        fid = upload.json()["fileId"]
        with self.sessions() as db:
            row = db.get(self.Document, fid)
            self.assertEqual((row.user_id, row.state), ("alice", "ready"))
        self.assertEqual(self.collection.get()["metadatas"], [{"fileId": fid, "user_id": "alice"}])
        self.collection.add(ids=["legacy", "foreign"], documents=["legacy", "foreign"],
                            embeddings=[[1., 0.]] * 2, metadatas=[{"fileId": fid}, {"fileId": fid, "user_id": "bob"}])
        self.assertEqual(self.execute(fid).json()["sources"], [{"text": "owned text\n", "source": "owned.pdf"}])
        self.identity.return_value = "bob"
        self.assertEqual(self.execute(fid).status_code, 404)
        self.assertEqual(self.api.delete("/workflow/documents/" + fid).status_code, 404)
        self.identity.return_value = "alice"
        self.assertEqual(self.api.delete("/workflow/documents/" + fid).status_code, 204)
        self.assertEqual(self.execute(fid).status_code, 404)
        self.assertEqual(set(self.collection.get()["ids"]), {"legacy", "foreign"})

    def test_legacy_rows_are_inaccessible(self):
        with self.sessions.begin() as db:
            db.add_all([self.Document(id="unknown", user_id=None, state="ready"),
                        self.Document(id="legacy", user_id="alice", state="legacy")])
        for fid in ("unknown", "legacy", "missing"):
            self.assertEqual(self.execute(fid).status_code, 404)
            self.assertEqual(self.api.delete("/workflow/documents/" + fid).status_code, 404)

    def test_partial_upload_is_compensated(self):
        original = self.vector.store_chunks
        def interrupted(*args):
            original(*args)
            raise RuntimeError("simulated post-write failure")
        with patch.object(self.vector, "store_chunks", side_effect=interrupted):
            self.assertEqual(self.upload().status_code, 503)
        self.assertEqual(self.collection.count(), 0)
        with self.sessions() as db:
            self.assertEqual(db.query(self.Document).count(), 0)

    def test_failed_sql_publication_removes_partial_vectors(self):
        from sqlalchemy import event

        def fail_ready_write(session, context, instances):
            if any(row.state == "ready" for row in session.dirty):
                raise RuntimeError("simulated SQL flush failure")

        event.listen(self.sessions, "before_flush", fail_ready_write)
        try:
            self.assertEqual(self.upload().status_code, 503)
        finally:
            event.remove(self.sessions, "before_flush", fail_ready_write)
        self.assertEqual(self.collection.count(), 0)
        with self.sessions() as db:
            self.assertEqual(db.query(self.Document).count(), 0)

    def test_lost_ready_commit_acknowledgment_preserves_published_document(self):
        from sqlalchemy import event

        commits = []
        def interrupt_after_publication(session):
            commits.append(True)
            if len(commits) == 2:
                raise RuntimeError("lost commit acknowledgment")

        event.listen(self.sessions, "after_commit", interrupt_after_publication)
        try:
            response = self.upload()
        finally:
            event.remove(self.sessions, "after_commit", interrupt_after_publication)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.execute(response.json()["fileId"]).status_code, 200)
        self.assertEqual(self.collection.count(), 1)

    def test_failed_cleanup_remains_private_and_retryable(self):
        with patch.object(self.vector, "store_chunks", side_effect=RuntimeError()), patch.object(self.vector, "delete_chunks", side_effect=RuntimeError()):
            self.assertEqual(self.upload().status_code, 503)
        with self.sessions() as db:
            row = db.query(self.Document).one()
            fid = row.id
            self.assertIn(row.state, ("pending", "deleting"))
        self.assertEqual(self.execute(fid).status_code, 404)
        self.assertEqual(self.api.delete("/workflow/documents/" + fid).status_code, 204)

    def test_interrupted_delete_hides_document_until_retry(self):
        fid = self.upload().json()["fileId"]
        with patch.object(self.vector, "delete_chunks", side_effect=RuntimeError()):
            self.assertEqual(self.api.delete("/workflow/documents/" + fid).status_code, 503)
        self.assertEqual(self.execute(fid).status_code, 404)
        with self.sessions() as db:
            self.assertEqual(db.get(self.Document, fid).state, "deleting")
        self.assertEqual(self.api.delete("/workflow/documents/" + fid).status_code, 204)
