"""Private datasets, immutable fitted versions and prediction evidence."""
from sqlalchemy import BigInteger, DateTime, Double, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import mapped_column

from models.storage.database import Base

JSONText = Text().with_variant(LONGTEXT(), "mysql")
PREFIX = "myai_agent_studio_scenario_"


class ScenarioDataset(Base):
    __tablename__ = PREFIX + "dataset"
    __table_args__ = (UniqueConstraint("agent_id", "sha256"), Base.__table_args__)
    id = mapped_column(String(32), primary_key=True)
    agent_id = mapped_column(BigInteger, nullable=False)
    created_by = mapped_column(String(64), nullable=False)
    filename = mapped_column(String(255), nullable=False)
    size_bytes = mapped_column(BigInteger, nullable=False)
    sha256 = mapped_column(String(64), nullable=False)
    details = mapped_column(JSONText, nullable=False)
    created_at = mapped_column(DateTime, server_default=func.current_timestamp(), nullable=False)


class ScenarioModel(Base):
    __tablename__ = PREFIX + "model"
    __table_args__ = (
        UniqueConstraint("agent_id", "version_no"), UniqueConstraint("agent_id", "request_id"),
        Index("idx_studio_scenario_queue", "status", "created_at"),
        Index("idx_studio_scenario_lease", "status", "lease_until"), Base.__table_args__,
    )
    id = mapped_column(String(32), primary_key=True)
    agent_id = mapped_column(BigInteger, nullable=False)
    version_no = mapped_column(Integer, nullable=False)
    request_id = mapped_column(String(32), nullable=False)
    request_hash = mapped_column(String(64), nullable=False)
    dataset_id = mapped_column(String(32), nullable=False)
    schema_json = mapped_column(JSONText, nullable=False)
    schema_hash = mapped_column(String(64), nullable=False)
    status = mapped_column(String(16), nullable=False)
    token = mapped_column(String(32))
    lease_until = mapped_column(DateTime)
    created_at = mapped_column(DateTime, server_default=func.current_timestamp(), nullable=False)
    finished_at = mapped_column(DateTime)
    error = mapped_column(Text)
    artifact = mapped_column(JSONText)
    report = mapped_column(JSONText)


class ScenarioPrediction(Base):
    __tablename__ = PREFIX + "prediction"
    __table_args__ = (
        UniqueConstraint("agent_id", "request_id"),
        Index("idx_studio_scenario_history", "agent_id", "created_at"),
        Index("idx_studio_scenario_feedback", "agent_id", "schema_hash", "target_time"),
        Base.__table_args__,
    )
    id = mapped_column(String(32), primary_key=True)
    agent_id = mapped_column(BigInteger, nullable=False)
    model_id = mapped_column(String(32), nullable=False)
    schema_hash = mapped_column(String(64), nullable=False)
    request_id = mapped_column(String(32), nullable=False)
    request_hash = mapped_column(String(64), nullable=False)
    features = mapped_column(JSONText, nullable=False)
    target_time = mapped_column(String(32))
    result = mapped_column(JSONText, nullable=False)
    actual = mapped_column(Double)
    actual_at = mapped_column(DateTime)
    revision = mapped_column(Integer, nullable=False, default=0)
    created_by = mapped_column(String(64), nullable=False)
    created_at = mapped_column(DateTime, server_default=func.current_timestamp(), nullable=False)


class ScenarioFeedback(Base):
    __tablename__ = PREFIX + "model_feedback"
    model_id = mapped_column(String(32), primary_key=True)
    prediction_id = mapped_column(String(32), primary_key=True)
    actual = mapped_column(Double, nullable=False)
    revision = mapped_column(Integer, nullable=False)


SCENARIO_TABLES = (ScenarioDataset, ScenarioModel, ScenarioPrediction, ScenarioFeedback)
