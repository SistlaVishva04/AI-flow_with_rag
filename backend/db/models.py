from sqlalchemy import Column, String, Text, DateTime
from datetime import datetime
from db.database import Base
from sqlalchemy import CheckConstraint, ForeignKey
class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (CheckConstraint("state IN ('legacy', 'pending', 'ready', 'deleting')",
                                      name="documents_state_check"),)

    id = Column(String, primary_key=True, index=True)
    user_id = Column(String, index=True)
    state = Column(String, nullable=False, server_default="legacy")
    filename = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)


class Workflow(Base):
    __tablename__ = "workflows"

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True)
    name = Column(String)
    data = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


class ChatLog(Base):
    __tablename__ = "chat_logs"

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True)
    workflow_id = Column(String, ForeignKey("workflows.id"))
    query = Column(Text)
    answer = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
