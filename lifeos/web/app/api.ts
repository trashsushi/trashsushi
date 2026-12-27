export type Obligation = {
  id: number;
  document_id: number;
  title: string;
  kind: string;
  due_date: string | null;
  amount: string | null;
  currency: string | null;
  source_quote: string;
  quote_verified: boolean | null;
  status: "proposed" | "open" | "done" | "dismissed";
};
export type Doc = { id: number; title: string; summary: string; created_at: string };
export type AuditEvent = { id: number; action: string; created_at: string; title: string | null };

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T = void>(path: string, method = "GET", body?: FormData | object): Promise<T> {
  const form = body instanceof FormData;
  const response = await fetch(`/api/${path}`, {
    method,
    headers: body && !form ? { "Content-Type": "application/json" } : undefined,
    body: form ? body : body && JSON.stringify(body),
  }).catch(() => {
    throw new ApiError(0, "Could not reach LifeOS. Check your connection.");
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    // Validation errors arrive as a list, everything else as a readable sentence.
    throw new ApiError(response.status, typeof detail === "string" ? detail : "Something went wrong. Please try again.");
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
