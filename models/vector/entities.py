"""ORM entities for this domain; fresh-system schema."""
from sqlalchemy import String, Text
from sqlalchemy.orm import mapped_column
from models.storage.database import Base


class VectorDocument(Base):
    __tablename__ = 'myai_vector_documents'
    __table_args__ = Base.__table_args__
    id = mapped_column(String(90), nullable=False, primary_key=True)
    collection_name = mapped_column(String(90), nullable=False)
    document = mapped_column(Text, nullable=False)
    metadata_json = mapped_column('metadata', Text, nullable=True)
