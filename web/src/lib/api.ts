import { getMeta, type SessionInfo } from "./db";
import { uuid7 } from "./uuid7";

/** The server answered with an error, in its one shape. */
export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, readonly message_ar: string,
              readonly details: Record<string, unknown> = {}) {
    super(code);
  }
}
/** No answer that can be trusted: no network, or the server is not up. */
export class Unreachable extends Error {}

interface Init {
  method?: string;
  body?: unknown;
  /** A part of a file. A slow network needs longer for it. */
  raw?: ArrayBuffer;
  /** The same key for the same intention: asking again does it once. */
  key?: string;
  csrf?: string;
}

export async function api<T>(path: string, init: Init = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init.raw) headers["Content-Type"] = "application/octet-stream";
  else if (init.body !== undefined) headers["Content-Type"] = "application/json";
  if (init.method === "POST") headers["Idempotency-Key"] = init.key ?? uuid7();
  if (init.method && init.method !== "GET")
    headers["X-CSRFToken"] = init.csrf ?? (await getMeta<SessionInfo>("session"))?.csrf_token ?? "";
  let response: Response;
  let text: string;
  try {
    response = await fetch(`/api/v1${path}`, {
      method: init.method ?? "GET",
      headers,
      body: init.raw ?? (init.body === undefined ? undefined : JSON.stringify(init.body)),
      credentials: "same-origin",
      cache: "no-store",
      signal: AbortSignal.timeout(init.raw ? 120_000 : 20_000),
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

/** What to tell the user about a request that failed. */
export const reasonOf = (why: unknown, offline = "هذا الفعل يحتاج اتصالاً. تحقق من الشبكة ثم أعد المحاولة."): string =>
  why instanceof ApiError && why.message_ar ? why.message_ar
    : why instanceof Unreachable ? offline : "حدث خطأ غير متوقع. أعد المحاولة.";

/** Saves a file the server makes. */
export async function download(path: string, name: string): Promise<void> {
  const response = await fetch(`/api/v1${path}`, { credentials: "same-origin", cache: "no-store" })
    .catch((cause) => { throw new Unreachable("no answer", { cause }); });
  if (!response.ok) {
    const error = (await response.json().catch(() => ({}))) as { code?: string; message_ar?: string };
    throw new ApiError(response.status, error.code ?? "", error.message_ar ?? "");
  }
  const url = URL.createObjectURL(await response.blob());
  const link = Object.assign(document.createElement("a"), { href: url, download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
