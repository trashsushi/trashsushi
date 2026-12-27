import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

import ai
import config
from db import AuditEvent, Document, Obligation, User, get_db

log = logging.getLogger("uvicorn.error")
MAX_TEXT = 50_000
MAX_FILE = 8 * 1024 * 1024  # web proxies at most 10 MB

app = FastAPI(
    title="LifeOS",
    docs_url="/api/docs" if config.DEV else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if config.DEV else None,
)
# SameSite=Lax is the CSRF defence: every state change is a POST or DELETE, which other sites
# cannot send with this cookie.
# shortcut: signed cookies cannot be revoked server-side, use a sessions table before launch
app.add_middleware(
    SessionMiddleware,
    secret_key=config.SESSION_SECRET,
    same_site="lax",
    https_only=not config.DEV,
    max_age=7 * 24 * 3600,
)

oauth = OAuth()
oauth.register(
    "google",
    client_id=config.GOOGLE_CLIENT_ID,
    client_secret=config.GOOGLE_CLIENT_SECRET,
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email", "code_challenge_method": "S256"},
)

Db = Annotated[Session, Depends(get_db)]


def current_user(request: Request, db: Db) -> User:
    user = db.get(User, request.session.get("user_id", 0))
    if user is None:
        raise HTTPException(401, "Please sign in.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


# --- Accounts ---


def sign_in(request: Request, db: Session, sub: str, email: str) -> None:
    user_id = db.scalar(
        insert(User)
        .values(google_sub=sub, email=email)
        .on_conflict_do_update(index_elements=[User.google_sub], set_={"email": email})
        .returning(User.id)
    )
    db.commit()
    request.session.clear()
    request.session["user_id"] = user_id


@app.get("/api/auth/options")
def auth_options():
    return {"google": bool(config.GOOGLE_CLIENT_ID), "dev": config.DEV}


@app.get("/api/auth/login")
async def login(request: Request):
    if not config.GOOGLE_CLIENT_ID:
        raise HTTPException(503, "Google sign-in is not configured.")
    return await oauth.google.authorize_redirect(request, f"{config.APP_URL}/api/auth/callback")


@app.get("/api/auth/callback")
async def callback(request: Request, db: Db):
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError:
        return RedirectResponse(f"{config.APP_URL}/?error=signin")
    sign_in(request, db, token["userinfo"]["sub"], token["userinfo"]["email"])
    return RedirectResponse(config.APP_URL)


if config.DEV:

    @app.post("/api/auth/dev", status_code=204)
    def dev_login(request: Request, db: Db):
        sign_in(request, db, "dev", "dev@localhost")


@app.post("/api/auth/logout", status_code=204)
def logout(request: Request):
    request.session.clear()


@app.get("/api/me")
def me(user: CurrentUser):
    return {"email": user.email}


@app.delete("/api/me", status_code=204)
def delete_account(request: Request, user: CurrentUser, db: Db):
    db.execute(delete(User).where(User.id == user.id))  # everything else cascades
    db.commit()
    request.session.clear()


# --- Documents ---


class ObligationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    document_id: int
    title: str
    kind: str
    due_date: date | None
    amount: Decimal | None
    currency: str | None
    source_quote: str
    quote_verified: bool | None
    status: str


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    summary: str
    created_at: datetime


def reserve_analysis(user: User, db: Session) -> None:
    """Counts the attempt before the paid call. The row lock stops parallel requests overspending."""
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    month = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = db.scalar(
        select(func.count()).where(
            AuditEvent.user_id == user.id,
            AuditEvent.action == "analysis_requested",
            AuditEvent.created_at >= month,
        )
    )
    if used >= config.MONTHLY_ANALYSES:
        raise HTTPException(429, f"You have used your {config.MONTHLY_ANALYSES} analyses this month.")
    db.add(AuditEvent(user_id=user.id, action="analysis_requested"))
    db.commit()


def clean(value: str, limit: int) -> str:
    return value.replace("\x00", "").strip()[:limit]


# shortcut: runs inside the request, move to a job queue when analyses regularly queue or time out
@app.post("/api/documents", status_code=201)
def create_document(
    user: CurrentUser,
    db: Db,
    text: Annotated[str | None, Form(max_length=MAX_TEXT)] = None,
    file: UploadFile | None = None,
) -> DocumentOut:
    text = (text or "").strip() or None
    if (text is None) == (file is None):
        raise HTTPException(422, "Send either text or one file.")
    data = None
    if file is not None:
        data = file.file.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise HTTPException(413, "The file is larger than 8 MB.")
        if ai.detect_type(data) is None:
            raise HTTPException(415, "Only PDF, PNG and JPEG files are supported.")
    if not config.OPENAI_MODEL:
        raise HTTPException(503, "Document analysis is not configured.")

    user_id = user.id
    reserve_analysis(user, db)  # commits, so no connection is held during the slow call
    try:
        result = ai.analyze(text, data)
    except ai.AnalysisFailed as e:
        log.warning("Analysis failed: %s", e)
        raise HTTPException(502, "We could not analyze this document. Please try again.")

    # The account may have been deleted during the call.
    if db.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
        raise HTTPException(401, "Please sign in.")
    document = Document(
        user_id=user_id, title=clean(result.title, 200) or "Untitled", summary=clean(result.summary, 4000)
    )
    db.add(document)
    db.flush()
    for o in result.obligations[:50]:
        amount = ai.clean_amount(o.amount)
        db.add(
            Obligation(
                user_id=user_id,
                document_id=document.id,
                title=clean(o.title, 200) or "Untitled",
                kind=o.kind,
                due_date=o.due_date,
                amount=amount,
                currency=clean(o.currency, 3).upper() if o.currency and amount is not None else None,
                source_quote=clean(o.source_quote, 1000),
                quote_verified=ai.quote_in_text(o.source_quote, text) if text else None,
            )
        )
    db.commit()
    return document


@app.get("/api/documents")
def list_documents(user: CurrentUser, db: Db) -> list[DocumentOut]:
    return db.scalars(select(Document).where(Document.user_id == user.id).order_by(Document.id.desc()))


@app.delete("/api/documents/{document_id}", status_code=204)
def delete_document(document_id: int, user: CurrentUser, db: Db):
    """Also deletes the tasks that came from the document."""
    deleted = db.execute(delete(Document).where(Document.id == document_id, Document.user_id == user.id))
    if deleted.rowcount == 0:
        raise HTTPException(404, "Document not found.")
    db.add(AuditEvent(user_id=user.id, action="document_deleted"))
    db.commit()


# --- Obligations: proposed -> open -> done, or proposed -> dismissed ---


@app.get("/api/obligations")
def list_obligations(user: CurrentUser, db: Db) -> list[ObligationOut]:
    return db.scalars(
        select(Obligation)
        .where(Obligation.user_id == user.id)
        .order_by(Obligation.due_date.asc().nulls_last(), Obligation.id)
    )


def transition(db: Session, user: User, obligation_id: int, action: str, old: str, **values) -> Obligation:
    # The status check is part of the UPDATE, so a double click or stale tab cannot apply it twice.
    obligation = db.scalar(
        update(Obligation)
        .where(Obligation.id == obligation_id, Obligation.user_id == user.id, Obligation.status == old)
        .values(**values)
        .returning(Obligation)
    )
    if obligation is None:
        raise HTTPException(409, "This item was already changed or does not exist. Refresh the page.")
    db.add(AuditEvent(user_id=user.id, action=action, obligation_id=obligation_id))
    db.commit()
    return obligation


class Approval(BaseModel):
    """What the user saw and confirmed, including any correction. Both fields are required."""

    title: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]*\S[^\x00]*$")
    due_date: date | None


@app.post("/api/obligations/{obligation_id}/approve")
def approve(obligation_id: int, body: Approval, user: CurrentUser, db: Db) -> ObligationOut:
    return transition(
        db, user, obligation_id, "approve", "proposed", status="open", title=body.title, due_date=body.due_date
    )


TRANSITIONS = {
    "dismiss": ("proposed", "dismissed"),
    "restore": ("dismissed", "proposed"),
    "complete": ("open", "done"),
    "reopen": ("done", "open"),
}


@app.post("/api/obligations/{obligation_id}/{action}")
def change_status(
    obligation_id: int,
    action: Literal["dismiss", "restore", "complete", "reopen"],
    user: CurrentUser,
    db: Db,
) -> ObligationOut:
    old, new = TRANSITIONS[action]
    return transition(db, user, obligation_id, action, old, status=new)


@app.get("/api/audit")
def audit(user: CurrentUser, db: Db):
    rows = db.execute(
        select(AuditEvent.id, AuditEvent.action, AuditEvent.created_at, Obligation.title)
        .outerjoin(Obligation, Obligation.id == AuditEvent.obligation_id)
        .where(AuditEvent.user_id == user.id)
        .order_by(AuditEvent.id.desc())
        .limit(100)
    )
    return [row._asdict() for row in rows]


@app.get("/api/health")
def health(db: Db):
    db.execute(select(1))
    return {"ok": True}
