import { api } from "./api";
import { getMeta, type SessionInfo, setMeta, unsent, wipe } from "./db";
import { passwordGiven } from "./lock";
import { runSync } from "./sync";
import { uuid7 } from "./uuid7";

type Answer = { signed_in: boolean; csrf_token: string } & Partial<SessionInfo>;

/** The device holds unsent work of someone else. Signing in now would mix or lose it. */
export class OtherAccountsWork extends Error {
  constructor(readonly count: number) {
    super("other account");
  }
}

function deviceName(): string {
  const ua = navigator.userAgent;
  const system = /iPhone|iPad/.test(ua) ? "iPhone" : /Android/.test(ua) ? "Android" : /Mac/.test(ua) ? "Mac"
    : /Windows/.test(ua) ? "Windows" : "Linux";
  const browser = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : "Safari";
  return `${system} · ${browser}`;
}

export async function signIn(login: string, password: string, tenant_id?: string, discard = false): Promise<SessionInfo> {
  const { csrf_token } = await api<Answer>("/session");
  let client_id = await getMeta<string>("client_id");
  if (!client_id) await setMeta("client_id", (client_id = uuid7()));
  const session = (await api<Answer>("/session", {
    method: "POST", csrf: csrf_token,
    body: { login, password, client_id, device_name: deviceName(), ...(tenant_id && { tenant_id }) },
  })) as SessionInfo;

  const before = await getMeta<SessionInfo>("session");
  if (before?.user.id !== session.user.id || before.tenant.id !== session.tenant.id) {
    const left = before ? await unsent() : 0;
    if (left && !discard) {
      await api("/session", { method: "DELETE", csrf: session.csrf_token });
      throw new OtherAccountsWork(left);
    }
    await wipe();
    await setMeta("client_id", client_id);
  } else await passwordGiven();
  await setMeta("session", session);
  // Without this the browser may clear the data of a site it thinks is unused.
  void navigator.storage?.persist?.().catch(() => false);
  return session;
}

export async function signOut(): Promise<void> {
  // The device forgets even when the server cannot be told now.
  await api("/session", { method: "DELETE" }).catch(() => {});
  await wipe();
}

/** Before signing out: send what can be sent, then say how much would be lost. */
export async function unsentAfterTrying(): Promise<number> {
  if (await unsent()) await runSync().catch(() => {});
  return unsent();
}
