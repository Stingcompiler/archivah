"use client";

import { Button } from "./ui";

/** Both values side by side; the user decides (A7). Works offline: the choice waits like any other change. */
export function ConflictCard({ mine, server, onChoose }:
  { mine: string; server: string; onChoose: (choice: "mine" | "server") => void }) {
  return (
    <article className="flex flex-col gap-4 rounded-lg border border-line bg-surface p-4">
      <p>عدّل شخص آخر هذه الملاحظة قبل وصول تعديلك. اختر القيمة التي تبقى.</p>
      <dl className="grid gap-3 md:grid-cols-2">
        {[["قيمتي", mine], ["قيمة الخادم", server]].map(([label, value]) => (
          <div key={label} className="rounded-md bg-surface-subtle p-3">
            <dt className="text-caption text-ink-muted">{label}</dt>
            <dd className="whitespace-pre-wrap break-words" dir="auto">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-col gap-2 md:flex-row">
        <Button kind="secondary" onClick={() => onChoose("mine")}>أبقِ قيمتي</Button>
        <Button kind="secondary" onClick={() => onChoose("server")}>خذ قيمة الخادم</Button>
      </div>
    </article>
  );
}
