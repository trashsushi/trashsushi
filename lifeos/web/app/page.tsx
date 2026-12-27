"use client";

import { type FormEvent, type ReactNode, useCallback, useEffect, useState } from "react";
import { api, ApiError, type AuditEvent, type Doc, type Obligation } from "./api";

const AUDIT_LABELS: Record<string, string> = {
  analysis_requested: "Sent a document for analysis",
  document_deleted: "Deleted a document and its tasks",
  approve: "Approved",
  dismiss: "Dismissed",
  restore: "Restored",
  complete: "Completed",
  reopen: "Reopened",
};

type Data = { docs: Doc[]; items: Obligation[]; audit: AuditEvent[] };
type Act = (path: string, method?: string, body?: FormData | object) => Promise<boolean>;

export default function Home() {
  const [email, setEmail] = useState<string | null>();
  const [data, setData] = useState<Data>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setEmail((await api<{ email: string }>("me")).email);
      const [docs, items, audit] = await Promise.all([
        api<Doc[]>("documents"),
        api<Obligation[]>("obligations"),
        api<AuditEvent[]>("audit"),
      ]);
      setData({ docs, items, audit });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setEmail(null);
        setData(undefined);
      } else setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    if (new URLSearchParams(location.search).get("error") === "signin") setError("Sign-in did not finish. Please try again.");
    load();
  }, [load]);

  const act: Act = async (path, method = "POST", body) => {
    setBusy(true);
    setError("");
    try {
      await api(path, method, body);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      await load();
      setBusy(false);
    }
  };

  const alert = <p role="alert" className="error">{error}</p>;
  if (email === null) return <SignIn act={act}>{alert}</SignIn>;
  if (!data) return <main>{error ? alert : <p className="muted">Loading…</p>}</main>;

  const by = (...statuses: string[]) => data.items.filter((i) => statuses.includes(i.status));
  const proposed = by("proposed");
  const open = by("open");
  const closed = by("done", "dismissed");
  const docTitle = new Map(data.docs.map((d) => [d.id, d.title]));

  return (
    <>
      <header>
        <strong className="brand">LifeOS</strong>
        <span className="muted">{email}</span>
        <button className="quiet" disabled={busy} onClick={() => act("auth/logout")}>Sign out</button>
      </header>
      <main>
        {alert}
        <AddDocument act={act} busy={busy} />

        {proposed.length > 0 && (
          <section aria-labelledby="review">
            <h2 id="review">Needs your review <span className="count">{proposed.length}</span></h2>
            <p className="muted">Nothing becomes a task until you approve it. Check the title and date against the source.</p>
            {proposed.map((item) => (
              <Proposal key={item.id} item={item} from={docTitle.get(item.document_id)} act={act} busy={busy} />
            ))}
          </section>
        )}

        <section aria-labelledby="tasks">
          <h2 id="tasks">Your tasks</h2>
          {open.length === 0 && <p className="muted">No open tasks. Add a bill, notice or email above to get started.</p>}
          <ul>
            {open.map((item) => (
              <li key={item.id} className="row">
                <div>
                  <span className="title">{item.title}</span>
                  <span className="muted">{[money(item), docTitle.get(item.document_id)].filter(Boolean).join(" · ")}</span>
                </div>
                <Due date={item.due_date} />
                <button disabled={busy} aria-label={`Mark done: ${item.title}`} onClick={() => act(`obligations/${item.id}/complete`)}>Done</button>
              </li>
            ))}
          </ul>
        </section>

        {closed.length > 0 && (
          <details>
            <summary>Done and dismissed ({closed.length})</summary>
            <ul>
              {closed.map((item) => {
                const undo = item.status === "done" ? "reopen" : "restore";
                return (
                  <li key={item.id} className="row">
                    <div>
                      <span className="title">{item.title}</span>
                      <span className="muted">{item.status === "done" ? "Done" : "Dismissed"}</span>
                    </div>
                    <button className="quiet" disabled={busy} aria-label={`${undo === "reopen" ? "Reopen" : "Restore"}: ${item.title}`} onClick={() => act(`obligations/${item.id}/${undo}`)}>
                      {undo === "reopen" ? "Reopen" : "Restore"}
                    </button>
                  </li>
                );
              })}
            </ul>
          </details>
        )}

        {data.docs.length > 0 && (
          <section aria-labelledby="documents">
            <h2 id="documents">Documents explained</h2>
            {data.docs.map((doc) => (
              <details key={doc.id} open={doc.id === data.docs[0].id}>
                <summary>{doc.title}</summary>
                <p className="prose">{doc.summary}</p>
                <button
                  className="quiet danger"
                  disabled={busy}
                  onClick={() => confirm(`Delete “${doc.title}” and the tasks that came from it?`) && act(`documents/${doc.id}`, "DELETE")}
                >
                  Delete document and its tasks
                </button>
              </details>
            ))}
          </section>
        )}

        <details>
          <summary>History</summary>
          <ul>
            {data.audit.map((event) => (
              <li key={event.id} className="row">
                <span>{AUDIT_LABELS[event.action] ?? event.action}{event.title && `: ${event.title}`}</span>
                <time className="muted" dateTime={event.created_at}>{new Date(event.created_at).toLocaleString()}</time>
              </li>
            ))}
          </ul>
        </details>

        <footer>
          <button
            className="quiet danger"
            disabled={busy}
            onClick={() => confirm("Permanently delete your account, documents, tasks and history?") && act("me", "DELETE")}
          >
            Delete my account
          </button>
        </footer>
      </main>
    </>
  );
}

function SignIn({ act, children }: { act: Act; children: ReactNode }) {
  const [options, setOptions] = useState<{ google: boolean; dev: boolean }>();
  useEffect(() => {
    api<{ google: boolean; dev: boolean }>("auth/options").then(setOptions, () => {});
  }, []);
  return (
    <main className="signin">
      <strong className="brand">LifeOS</strong>
      <h1>Know what every bill and notice wants from you.</h1>
      <p>Paste an email or upload a document. LifeOS explains it, finds the deadlines, and waits for your approval.</p>
      {children}
      {options?.google && <a className="button primary" href="/api/auth/login">Continue with Google</a>}
      {options?.dev && <button onClick={() => act("auth/dev")}>Developer sign-in</button>}
    </main>
  );
}

function AddDocument({ act, busy }: { act: Act; busy: boolean }) {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File>();
  const [working, setWorking] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const body = new FormData();
    if (file) body.set("file", file);
    else body.set("text", text);
    setWorking(true);
    if (await act("documents", "POST", body)) {
      form.reset();
      setText("");
      setFile(undefined);
    }
    setWorking(false);
  }

  return (
    <form className="add" onSubmit={submit}>
      <label htmlFor="text">Paste an email, bill or notice</label>
      <textarea id="text" rows={5} maxLength={50000} value={text} disabled={!!file || working} onChange={(e) => setText(e.target.value)} />
      <label htmlFor="file">Or upload a PDF or photo (up to 8 MB)</label>
      <input id="file" type="file" accept=".pdf,.png,.jpg,.jpeg" disabled={working} onChange={(e) => setFile(e.target.files?.[0])} />
      <button className="primary" disabled={busy || (!file && !text.trim())}>{working ? "Reading… this can take a minute" : "Explain it and find deadlines"}</button>
      <p className="muted">Sent to OpenAI for analysis. LifeOS keeps the summary, deadlines and short quotes, not the original.</p>
    </form>
  );
}

function Proposal({ item, from, act, busy }: { item: Obligation; from?: string; act: Act; busy: boolean }) {
  const [title, setTitle] = useState(item.title);
  const [due, setDue] = useState(item.due_date ?? "");
  return (
    <form
      className="proposal"
      onSubmit={(e) => {
        e.preventDefault();
        act(`obligations/${item.id}/approve`, "POST", { title, due_date: due || null });
      }}
    >
      <div className="fields">
        <label>Task<input required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} /></label>
        <label>Due<input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></label>
      </div>
      <blockquote>{item.source_quote || "No quote given"}</blockquote>
      {item.quote_verified === false && <p className="warn">This quote is not in the text you pasted. The AI may have made it up.</p>}
      {item.quote_verified === null && <p className="muted">Read from a file, so check this against the original.</p>}
      <div className="actions">
        <span className="muted">{[money(item), from].filter(Boolean).join(" · ")}</span>
        <button type="button" className="quiet" disabled={busy} aria-label={`Dismiss: ${item.title}`} onClick={() => act(`obligations/${item.id}/dismiss`)}>Dismiss</button>
        <button className="primary" disabled={busy} aria-label={`Approve: ${item.title}`}>Approve</button>
      </div>
    </form>
  );
}

function money({ amount, currency }: Obligation) {
  return amount && [currency, amount].filter(Boolean).join(" ");
}

function Due({ date }: { date: string | null }) {
  if (!date) return <span className="due muted">No date</span>;
  const [y, m, d] = date.split("-").map(Number);
  const now = new Date();
  // Whole calendar days in the user's time zone. UTC arithmetic avoids daylight-saving errors.
  const days = (Date.UTC(y, m - 1, d) - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())) / 86_400_000;
  const label = days < 0 ? "Overdue" : days === 0 ? "Today" : days === 1 ? "Tomorrow" : days <= 14 ? `In ${days} days` : "";
  return (
    <span className={`due ${days < 0 ? "overdue" : days <= 7 ? "soon" : ""}`}>
      {label && <b>{label}</b>}
      <time dateTime={date}>{new Date(y, m - 1, d).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}</time>
    </span>
  );
}
