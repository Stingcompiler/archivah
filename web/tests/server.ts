import type { Claim, Conflict, Note } from "@/lib/db";

interface Op { op_id: string; type: string; entity_id: string; payload: Record<string, string>; created_at_device: string }
type Outcome = "applied" | "conflict" | "rejected";

/** The server's promises, small: once per op_id, conflicts are kept, changes come by number. */
export class FakeServer {
  notes = new Map<string, Note>();
  conflicts = new Map<string, Conflict>();
  claims = new Map<string, Claim>();
  ops = new Map<string, { outcome: Outcome; version: number | null }>();
  log: { scope: string; type: string; id: string }[] = [];
  user = { id: "u1", name: "سارة" };
  epoch = "";
  features: string[] = [];
  signedIn = true;
  lost = ""; // the device an admin said is lost
  received: Op[][] = [];
  /** "down": no answer at all. "lost": the work is done but the answer never arrives. */
  fail: "down" | "lost" | "portal" | null = null;
  refuse: string | null = null;

  session = () => ({
    signed_in: this.signedIn, csrf_token: "t", user: this.user, tenant: { id: "t1", name: "مؤسسة" }, device_id: "d1",
    role: "admin", can_write: true, features: this.features, epoch: this.epoch,
  });

  private write(id: string, body: string, version: number) {
    const now = "2026-12-25T08:00:00Z";
    this.notes.set(id, { id, body, version, author: "سارة", created_at_device: now, updated_at: now });
    this.log.push({ scope: "notes", type: "note", id });
  }
  private find = (id: string) => this.notes.get(id) ?? this.conflicts.get(id) ?? this.claims.get(id) ?? null;
  /** The server as a backup would bring it back, under a new epoch. */
  backup() {
    const { notes, conflicts, claims, ops, log } = this;
    const kept = structuredClone({ notes, conflicts, claims, ops, log });
    return (epoch: string) => Object.assign(this, structuredClone(kept), { epoch });
  }
  /** Someone else's edit. */
  edit = (id: string, body: string) => this.write(id, body, this.notes.get(id)!.version + 1);

  private apply(op: Op): Outcome {
    if (op.payload.body === this.refuse) return "rejected";
    if (op.type === "note.create") return this.write(op.entity_id, op.payload.body!, 1), "applied";
    if (op.type === "conflict.resolve") {
      const c = this.conflicts.get(op.entity_id)!;
      this.conflicts.set(c.id, { ...c, status: op.payload.choice === "mine" ? "kept_mine" : "took_server" });
      this.log.push({ scope: "conflicts:mine", type: "syncconflict", id: c.id });
      if (op.payload.choice === "mine") this.edit(c.entity_id, c.mine);
      return "applied";
    }
    if (op.type === "claim.create" && this.features.includes("payments")) {
      this.claims.set(op.entity_id, { ...op.payload, id: op.entity_id, number: this.claims.size + 1, version: 1 } as unknown as Claim);
      this.log.push({ scope: "claims:mine", type: "paymentclaim", id: op.entity_id });
      return "applied";
    }
    const note = this.notes.get(op.entity_id);
    if (!note) return "rejected";
    const base = op.payload.after_op ? this.ops.get(op.payload.after_op)?.version : Number(op.payload.base_version);
    if (base === note.version) return this.edit(note.id, op.payload.body!), "applied";
    const id = `c${this.conflicts.size}`;
    this.conflicts.set(id, { id, entity_type: "note", entity_id: note.id, field: "body", mine: op.payload.body!,
                             server: note.body, status: "open", version: 1, created_at: "" });
    this.log.push({ scope: "conflicts:mine", type: "syncconflict", id });
    return "conflict";
  }

  fetch = async (url: string, init: RequestInit = {}): Promise<Response> => {
    if (this.fail === "down") throw new TypeError("network");
    if (this.fail === "portal") return new Response("<html>login to wifi</html>");
    const path = new URL(url, "http://x");
    const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
    if (path.pathname.endsWith("/session"))
      return json({ ...this.session(), wipe: !this.signedIn && Boolean(this.lost) && path.searchParams.get("device") === this.lost });
    if (!this.signedIn) return json({ code: "session_ended", message_ar: "" }, 401);
    if (path.pathname.endsWith("/sync/push")) {
      const { ops } = JSON.parse(String(init.body)) as { ops: Op[] };
      this.received.push(ops);
      const results = ops.map((op) => {
        const first = this.ops.get(op.op_id);
        const outcome = first?.outcome ?? this.apply(op);
        if (!first) this.ops.set(op.op_id, { outcome, version: outcome === "applied" ? this.notes.get(op.entity_id)?.version ?? null : null });
        const entity = this.find(op.entity_id);
        return { op_id: op.op_id, status: first ? "duplicate" : outcome, original: first?.outcome, entity, message_ar: "مرفوض" };
      });
      if (this.fail === "lost") throw new TypeError("network");
      return json({ results });
    }
    const since = Number(path.searchParams.get("since"));
    const scope = path.searchParams.get("scope");
    const rows = this.log.map((r, i) => ({ ...r, seq: i + 1 })).filter((r) => r.scope === scope && r.seq > since);
    return json({ more: false, next: rows.at(-1)?.seq ?? since, changes: rows.map((r) => ({
      type: r.type, id: r.id, deleted: false, data: this.find(r.id) })) });
  };
}
