"use client";

import { useOutbox, useSyncStatus } from "@/lib/hooks";
import { countItems } from "@/lib/text";

/** Always there, never interrupting (DESIGN_SYSTEM 6.4). */
export function SyncBar() {
  const { connection, sending } = useSyncStatus();
  const waiting = useOutbox()?.filter((i) => i.state !== "rejected").length ?? 0;
  const queue = waiting ? ` · ${countItems(waiting)} بانتظار الرفع` : "";
  const text = sending ? `جارٍ الرفع ${Math.min(sending.done + 1, sending.total)} من ${sending.total}`
    : connection === "online" ? `متصل${queue}`
    : connection === "offline" ? `بلا اتصال${queue}`
    : connection === "signed_out" ? `انتهت الجلسة${queue}`
    : connection === "server_error" ? `الخادم لا يستجيب الآن${queue}`
    : `جارٍ التحقق من الاتصال${queue}`;
  const tone = sending ? "bg-warn-bg text-warn" : connection === "online" ? "bg-ok-bg text-ok"
    : connection === "signed_out" || connection === "server_error" ? "bg-danger-bg text-danger" : "bg-neutral-bg text-neutral";
  return (
    <div role="status" data-testid="sync-bar"
      className={`safe-top layer-sync sticky top-0 px-gutter py-1 text-small font-medium ${tone}`}>{text}</div>
  );
}
