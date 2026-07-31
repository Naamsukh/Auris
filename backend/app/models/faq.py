import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base

# Dimension of the OpenAI FAQ embeddings. Single source of truth for the
# pgvector column width; keep in sync with settings.embedding_dim.
EMBEDDING_DIM = 1536


class FAQ(Base):
    __tablename__ = "faqs"
    # Retrieval always filters by property, so the composite index prunes to one
    # hotel's FAQs before the vector distance is computed. That prune is what
    # replaces the dropped HNSW index: exact scan over tens of rows is instant,
    # and unlike an ANN post-filter it cannot drop matching rows.
    __table_args__ = (Index("ix_faqs_tenant_property", "tenant_id", "property_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    property_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("properties.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    question: Mapped[str] = mapped_column(String(500), nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
