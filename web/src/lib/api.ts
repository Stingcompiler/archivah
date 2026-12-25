import { getMeta, type SessionInfo } from "./db";

/** The server answered with an error, in its one shape. */
export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, readonly message_ar: string,
              readonly details: Record<string, unknown> = {}) {
    super(code);
  }
}
/** No answer that can be trusted: no network, or the server is not up. */
export class Unreachable extends Error {}

export async function api<T>(path: string, init: { method?: string; body?: unknown; csrf?: string } = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  if (init.method && init.method !== "GET")
    headers["X-CSRFToken"] = init.csrf ?? (await getMeta<SessionInfo>("session"))?.csrf_token ?? "";
  let response: Response;
  let text: string;
  try {
    response = await fetch(`/api/v1${path}`, {
      method: init.method ?? "GET",
      headers,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      credentials: "same-origin",
      cache: "no-store",
      signal: AbortSignal.timeout(20_000),
    });
    text = await response.text();
  } catch (cause) {
    throw new Unreachable("no answer", { cause });
  }
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch (cause) {
    throw new Unreachable("not our server", { cause }); // a proxy page, or a network login page
  }
  if (!response.ok) {
    const error = data as { code?: string; message_ar?: string; details?: Record<string, unknown> };
    if (!error.code) throw new Unreachable("not our server");
    throw new ApiError(response.status, error.code, error.message_ar ?? "", error.details);
  }
  return data as T;
}
