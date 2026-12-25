import type { SessionInfo } from "./db";

/** What the screens offer. The server decides again on every request. */
export const has = (s: SessionInfo, unit: string) => s.features.includes(unit);
export const decides = (s: SessionInfo) => s.role === "admin" || s.role === "finance";
export const seesAll = (s: SessionInfo) => s.role !== "entry";
export const homeOf = (s: SessionInfo) =>
  has(s, "payments") ? "/claims/" : has(s, "documents") ? "/documents/" : "/notes/";
