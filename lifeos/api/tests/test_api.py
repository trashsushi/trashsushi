from datetime import date
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete, text
from sqlalchemy.orm import Session

import ai
import db
import main

BILL = "Your electric bill of $84.20 is due on   January 15, 2027."


@pytest.fixture(scope="session", autouse=True)
def schema():
    with db.engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    config = Config(Path(__file__).parent.parent / "alembic.ini")
    command.upgrade(config, "head")
    command.check(config)  # fails if a model changed without a migration


@pytest.fixture(autouse=True)
def empty(schema):
    with db.engine.begin() as c:
        c.execute(delete(db.User))


def client_for(sub, monkeypatch):
    client = TestClient(main.app)

    async def token(request):
        return {"userinfo": {"sub": sub, "email": f"{sub}@example.com"}}

    monkeypatch.setattr(main.oauth.google, "authorize_access_token", token)
    client.get("/api/auth/callback", follow_redirects=False)
    assert client.get("/api/me").json() == {"email": f"{sub}@example.com"}
    return client


@pytest.fixture
def alice(monkeypatch):
    return client_for("alice", monkeypatch)


@pytest.fixture(autouse=True)
def model(monkeypatch):
    def fake(text, file):
        return ai.Analysis(
            title="Electric bill",
            summary="You owe $84.20.",
            obligations=[
                ai.ExtractedObligation(
                    title="Pay electric bill",
                    kind="bill",
                    due_date=date(2027, 1, 15),
                    amount=84.2,
                    currency="usd",
                    source_quote="bill of $84.20 is due on January 15, 2027",
                ),
                ai.ExtractedObligation(
                    title="Invented", kind="other", due_date=None, amount=None, currency=None, source_quote="nope"
                ),
            ],
        )

    monkeypatch.setattr(ai, "analyze", fake)


def test_nothing_is_a_task_until_approved(alice):
    assert alice.post("/api/documents", data={"text": BILL}).status_code == 201
    bill, invented = alice.get("/api/obligations").json()
    assert (bill["status"], bill["amount"], bill["currency"]) == ("proposed", "84.20", "USD")
    assert (bill["quote_verified"], invented["quote_verified"]) == (True, False)

    url = f"/api/obligations/{bill['id']}"
    assert alice.post(f"{url}/complete").status_code == 409  # cannot skip approval
    assert alice.post(f"{url}/approve").status_code == 422  # must say what is approved
    body = {"title": "Pay ConEd", "due_date": "2027-01-10"}
    approved = alice.post(f"{url}/approve", json=body).json()
    assert (approved["status"], approved["title"], approved["due_date"]) == ("open", "Pay ConEd", "2027-01-10")
    assert alice.post(f"{url}/approve", json=body).status_code == 409  # not twice
    assert alice.post(f"{url}/complete").json()["status"] == "done"
    assert alice.post(f"{url}/reopen").json()["status"] == "open"

    other = f"/api/obligations/{invented['id']}"
    assert alice.post(f"{other}/dismiss").json()["status"] == "dismissed"
    assert alice.post(f"{other}/restore").json()["status"] == "proposed"
    actions = [e["action"] for e in alice.get("/api/audit").json()]
    assert actions == ["restore", "dismiss", "reopen", "complete", "approve", "analysis_requested"]


def test_users_cannot_reach_each_other(alice, monkeypatch):
    doc = alice.post("/api/documents", data={"text": BILL}).json()
    item = alice.get("/api/obligations").json()[0]
    bob = client_for("bob", monkeypatch)
    for path in ("documents", "obligations", "audit"):
        assert bob.get(f"/api/{path}").json() == []
    body = {"title": "x", "due_date": None}
    assert bob.post(f"/api/obligations/{item['id']}/approve", json=body).status_code == 409
    assert bob.post(f"/api/obligations/{item['id']}/dismiss").status_code == 409
    assert bob.delete(f"/api/documents/{doc['id']}").status_code == 404
    assert alice.get("/api/obligations").json()[0] == item


def test_every_data_route_needs_sign_in():
    public = {"/api/auth/options", "/api/auth/login", "/api/auth/callback", "/api/auth/dev", "/api/auth/logout"}
    public |= {"/api/health"}
    anonymous = TestClient(main.app)
    checked = 0
    for path, methods in main.app.openapi()["paths"].items():
        if path in public:
            continue
        url = path.replace("{action}", "dismiss").replace("{obligation_id}", "1").replace("{document_id}", "1")
        for method in methods:
            assert anonymous.request(method, url).status_code == 401, (method, path)
            checked += 1
    assert checked >= 8


def test_deletion(alice):
    doc = alice.post("/api/documents", data={"text": BILL}).json()
    assert alice.delete(f"/api/documents/{doc['id']}").status_code == 204
    assert alice.get("/api/obligations").json() == []
    alice.post("/api/documents", data={"text": BILL})
    assert alice.delete("/api/me").status_code == 204
    assert alice.get("/api/me").status_code == 401
    with Session(db.engine) as s:
        for table in (db.User, db.Document, db.Obligation, db.AuditEvent):
            assert s.query(table).count() == 0


def test_input_limits(alice, monkeypatch):
    def upload(data):
        return alice.post("/api/documents", files={"file": ("a.pdf", data, "application/pdf")}).status_code

    assert upload(b"<html>") == 415
    assert upload(b"%PDF-" + b"0" * main.MAX_FILE) == 413
    assert alice.post("/api/documents", data={"text": "x" * (main.MAX_TEXT + 1)}).status_code == 422
    assert alice.post("/api/documents", data={"text": "  "}).status_code == 422
    # None of those were charged. Failed analyses are.
    assert upload(b"%PDF-1.7") == 201
    assert alice.get("/api/obligations").json()[0]["quote_verified"] is None

    def fail(text, file):
        raise ai.AnalysisFailed("x")

    monkeypatch.setattr(ai, "analyze", fail)
    codes = [alice.post("/api/documents", data={"text": BILL}).status_code for _ in range(3)]
    assert codes == [502, 502, 429]


def test_google_redirect_uses_state_and_pkce():
    async def metadata():
        return {"authorization_endpoint": "https://accounts.google.com/auth"}

    main.oauth.google.load_server_metadata, original = metadata, main.oauth.google.load_server_metadata
    try:
        r = TestClient(main.app).get("/api/auth/login", follow_redirects=False)
    finally:
        main.oauth.google.load_server_metadata = original
    params = httpx.URL(r.headers["location"]).params
    assert params["redirect_uri"] == "http://localhost:3000/api/auth/callback"
    assert params["scope"] == "openid email"
    assert params["state"] and params["nonce"] and params["code_challenge"]


def test_callback_with_forged_state_is_rejected():
    client = TestClient(main.app)
    r = client.get("/api/auth/callback?state=forged&code=x", follow_redirects=False)
    assert r.headers["location"].endswith("?error=signin")
    assert client.get("/api/me").status_code == 401


def test_clean_amount():
    assert str(ai.clean_amount(19.999)) == "20.00"
    for bad in (None, float("nan"), float("inf"), -1, 1e12):
        assert ai.clean_amount(bad) is None
