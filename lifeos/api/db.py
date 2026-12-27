from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, create_engine, func
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

import config

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True)


def get_db():
    with Session(engine) as db:
        yield db


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}  # noqa: RUF012


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    google_sub: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Document(Base):
    """The analysis only. The original text or file is never stored."""

    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    summary: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Obligation(Base):
    """An AI proposal that becomes a task only when the user approves it."""

    __tablename__ = "obligations"
    __table_args__ = (CheckConstraint("status IN ('proposed', 'open', 'done', 'dismissed')", name="status_valid"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    kind: Mapped[str]
    due_date: Mapped[date | None]
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str | None]
    source_quote: Mapped[str]
    # None: the source was a file, so the quote could not be checked.
    quote_verified: Mapped[bool | None]
    status: Mapped[str] = mapped_column(server_default="proposed")


class AuditEvent(Base):
    """Append-only while the account exists. Never put document content in here."""

    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    action: Mapped[str]
    # No foreign key: history must outlive a deleted document.
    obligation_id: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
