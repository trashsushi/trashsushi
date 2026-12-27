# LifeOS

Turns bills, notices and emails into deadlines you approve. Milestone 1: paste text or upload a
PDF or photo, get a plain-language explanation, review the proposed tasks, track them.

## Run it

```sh
cd lifeos
cp .env.example .env    # fill in SESSION_SECRET, POSTGRES_PASSWORD, OPENAI_API_KEY, OPENAI_MODEL
docker compose up --build
```

Open http://localhost:3000 and choose "Developer sign-in".

Tests need a disposable PostgreSQL database, **which they wipe**. The default is
`lifeos:lifeos@localhost:5432/lifeos_test`; set `TEST_DATABASE_URL` to use another.

```sh
cd api && uv run pytest
```

After changing a table in `db.py`: `uv run alembic revision --autogenerate -m "what changed"`.

## How it works

```
browser -> web (Next.js, proxies /api) -> api (FastAPI) -> PostgreSQL
                                               \-> OpenAI (one document, no tools)
```

| Step | Where |
|---|---|
| Observe: only what the user pastes or uploads | `create_document` in `api/main.py` |
| Understand: fixed output schema | `api/ai.py` |
| Prepare: saved as `proposed`, with the source quote | `Obligation` in `api/db.py` |
| Approve: the user confirms the exact title and date | `approve` in `api/main.py` |
| Execute: `proposed -> open` in one atomic update | `transition` in `api/main.py` |
| Audit: written in the same transaction | `AuditEvent` in `api/db.py` |

## Security decisions

- **Prompt injection.** Documents are hostile input. Prompt wording does not stop injection, so
  the design limits what it can achieve: the model has no tools and sees no other user data, and
  its output is only a proposal. Pasted text also gets its quotes checked against the source.
- **Data minimization.** Originals are never stored by LifeOS. Summaries, tasks and quotes are.
  Requests set `store=False`, but OpenAI's own abuse-monitoring retention may still apply.
- **Isolation.** Every query filters by user. Tests cover cross-user access and anonymous access.
- **Sessions.** Signed, HttpOnly, SameSite=Lax cookies; Secure unless `LIFEOS_ENV=dev`.
- **Google sign-in** asks only for `openid email`. It grants no access to mail or calendars.

### Must be done before real users

- [ ] HTTPS, encrypted database disk and backups, a secrets manager
- [ ] Server-side sessions, so that sign-out revokes a stolen cookie
- [ ] Rate limits per IP and an OpenAI spending cap
- [ ] Privacy policy that names OpenAI as a processor
- [ ] Accuracy test on at least 50 real, consented documents (see milestone 1)
- [ ] Scam handling: a convincing fake invoice becomes a convincing proposal. The model is asked
      to flag scams, but that is a hint and not a control.

## Milestones

Each one starts only when the previous exit test passes.

1. **Paste and upload** (built). Exit: at least 95% of due dates correct and none invented on 50
   real documents; at least 4 of 10 test users come back in week 2 without a reminder.
2. **Reminders and Google Calendar.** An approved task can become a calendar event. Adds an
   `actions` table storing the exact payload the user approved, and encrypted OAuth tokens.
   Exit: users approve most proposals without editing them.
3. **Email in.** First a private forwarding address, which needs no Gmail permission. Then a
   read-only Gmail pilot in Google's testing mode. Exit: pilot users keep it connected.
4. **Paid plan and public Gmail access.** Billing, Google verification and security assessment.
5. **Later, only if users ask:** reply drafts, subscriptions, returns and warranties, household
   accounts, mobile apps.
