"""Persistent collection revisions shared by all RAG readers."""

from sqlalchemy import Integer, String, select, update
from sqlalchemy.orm import mapped_column

from models.storage.database import Base, get_database, insert_missing


class VectorCollectionVersion(Base):
    __tablename__ = 'myai_vector_collection_version'
    __table_args__ = dict(Base.__table_args__, mysql_row_format='DYNAMIC')
    collection_name = mapped_column(String(255), primary_key=True)
    revision = mapped_column(Integer, nullable=False, default=0)


def get_version(collection_name):
    with get_database().transaction() as session:
        return session.scalar(select(VectorCollectionVersion.revision)
                              .where(VectorCollectionVersion.collection_name == collection_name)) or 0


def bump_version(collection_name):
    with get_database().transaction() as session:
        insert_missing(session, VectorCollectionVersion,
                       {'collection_name': collection_name, 'revision': 0})
        session.execute(update(VectorCollectionVersion)
                        .where(VectorCollectionVersion.collection_name == collection_name)
                        .values(revision=VectorCollectionVersion.revision + 1))
