"""Offline API tests for the Supabase identity shared by chat and workflows."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ConnectError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from supabase_auth.errors import AuthApiError


class IdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Import the real routers without initializing the AI or vector services.
        backend = str(Path(__file__).resolve().parents[1])
        cls.lookup = Mock()
        client = SimpleNamespace(auth=SimpleNamespace(get_user=cls.lookup))
        stubs = {
            "supabase_client": SimpleNamespace(supabase=client),
            "services.orchestrator": SimpleNamespace(run_workflow=Mock()),
            "services.vector_service": SimpleNamespace(store_chunks=Mock()),
        }
        with patch.dict(os.environ, DATABASE_URL="sqlite://"), patch.dict(sys.modules, stubs), patch.object(sys, "path", [backend, *sys.path]):
            from db.database import Base
            from routers import chat, workflow
            from services import chat_service, workflow_service

        cls.base = Base
        cls.chat_service = chat_service
        cls.workflow_service = workflow_service
        app = FastAPI()
        app.include_router(chat.router, prefix="/chat")
        app.include_router(workflow.router, prefix="/workflow")
        cls.api = TestClient(app, raise_server_exceptions=False)
        cls.addClassCleanup(cls.api.close)

    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool,
                               connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        self.base.metadata.create_all(engine)
        for service in (self.chat_service, self.workflow_service):
            sessions = patch.object(service, "SessionLocal", sessionmaker(bind=engine))
            sessions.start()
            self.addCleanup(sessions.stop)
        self.lookup.reset_mock(side_effect=True)
        self.lookup.side_effect = lambda token: SimpleNamespace(
            user=SimpleNamespace(id={"token-a": "owner-a", "token-b": "owner-b"}[token])
        )
        self.owner = {"Authorization": "Bearer token-a"}
        self.other = {"Authorization": "Bearer token-b"}

    def test_workflow_and_chat_use_only_validated_identity(self):
        saved = self.api.post("/workflow/save", headers=self.owner,
                              json={"name": "Demo", "data": {}, "user_id": "owner-b"})
        self.assertEqual(saved.status_code, 200)
        workflow = saved.json()
        self.assertEqual(workflow["user_id"], "owner-a")
        workflow_id = workflow["id"]
        self.assertEqual(self.api.get("/workflow/list", headers=self.other).json(), [])
        self.assertEqual(self.api.get(f"/workflow/{workflow_id}", headers=self.owner).json()["id"], workflow_id)

        response = self.api.post("/chat/save", headers=self.owner, json={
            "workflow_id": workflow_id, "query": "hello", "answer": "hi", "user_id": "owner-b",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user_id"], "owner-a")
        history = self.api.get(f"/chat/{workflow_id}", headers=self.owner)
        self.assertEqual([row["id"] for row in history.json()], [response.json()["id"]])
        self.assertEqual(self.api.get(f"/chat/{workflow_id}", headers=self.other).json(), [])

    def test_chat_save_requires_workflow_ownership(self):
        workflow = self.api.post("/workflow/save", headers=self.owner,
                                 json={"name": "Owned workflow", "data": {}})
        self.assertEqual(workflow.status_code, 200)
        for workflow_id in (workflow.json()["id"], "missing-workflow"):
            with self.subTest(workflow_id=workflow_id):
                response = self.api.post("/chat/save", headers=self.other, json={
                    "workflow_id": workflow_id, "query": "hello", "answer": "hi",
                })
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json(), {"detail": "Workflow not found"})
                with self.chat_service.SessionLocal() as db:
                    self.assertEqual(db.query(self.chat_service.ChatLog).count(), 0)

    def test_missing_or_malformed_authorization_is_rejected_locally(self):
        for header in (None, "Basic dummy", "Bearer", "Bearer ", "Bearer one two"):
            with self.subTest(header=header):
                headers = {"Authorization": header} if header is not None else {}
                response = self.api.get("/chat/demo", headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers.get("www-authenticate"), "Bearer")
        self.lookup.assert_not_called()

    def test_invalid_token_or_missing_identity_is_unauthorized(self):
        for result in (AuthApiError("expired", 403, "bad_jwt"), None,
                       SimpleNamespace(user=None), SimpleNamespace(user=SimpleNamespace(id=""))):
            with self.subTest(result=type(result).__name__):
                self.lookup.side_effect = [result]
                response = self.api.get("/chat/demo", headers=self.owner)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers.get("www-authenticate"), "Bearer")

    def test_auth_provider_failures_return_safe_unavailable_response(self):
        for error in (ConnectError("private diagnostic"), AuthApiError("private diagnostic", 503, None)):
            with self.subTest(error=type(error).__name__):
                self.lookup.side_effect = error
                response = self.api.get("/chat/demo", headers=self.owner)
                self.assertEqual(response.status_code, 503)
                self.assertNotIn("private diagnostic", response.text)
