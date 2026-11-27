"""Installation-owned model and data-source configuration records."""

from sqlalchemy import JSON, Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from models.storage.database import Base, identifier_type


class _ConnectionFields:
    id: Mapped[str] = mapped_column(identifier_type(32), primary_key=True, comment="连接标识")
    name: Mapped[str] = mapped_column(String(100), comment="显示名称")
    version: Mapped[int] = mapped_column(Integer, comment="配置版本")
    enabled: Mapped[bool] = mapped_column(Boolean, comment="启用状态")
    settings: Mapped[dict] = mapped_column(JSON, comment="连接公共参数")
    credential: Mapped[str] = mapped_column(Text, comment="凭据密文")


class ModelConnection(_ConnectionFields, Base):
    __tablename__ = 'myai_model_connection'


class DataSource(_ConnectionFields, Base):
    __tablename__ = 'myai_data_source'
