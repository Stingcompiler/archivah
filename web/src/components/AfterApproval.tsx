"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useState } from "react";
import { decides } from "@/lib/access";
import { api, download } from "@/lib/api";
import type { Doc, SessionInfo } from "@/lib/db";
import { claimStatus } from "@/lib/labels";
import { useAction, useRemote } from "@/lib/remote";
import type { Filing } from "@/lib/types";
import { CopyText } from "./CopyText";
import { Button, Card, Checkbox, Input, Problem, StatusTag } from "./ui";
import { WhoseFile } from "./WhoseFile";

// Only who makes a verification code needs it.
const QrPicture = dynamic(() => import("./QrPicture"), { ssr: false });

/** A transfer receipt says which payment it is the paper of. */
function PaymentOf({ payment }: { payment: NonNullable<Filing["payment"]> }) {
  if (!("id" in payment)) return <p>لا مطالبة مسجلة برقم العملية هذا.</p>;
  const [tone, text] = claimStatus[payment.status!];
  return (
    <p className="flex flex-wrap items-center gap-3">
      <Link className="font-semibold text-link underline" href={`/claims/view/?id=${payment.id}`}>إشعار المطالبة رقم {payment.number}</Link>
      <StatusTag tone={tone}>{text}</StatusTag>
    </p>
  );
}

/** After approval: link it to the client's own record, give it a code to check, download it, or delete it. */
export default function AfterApproval({ doc, convert, session }: { doc: Doc; convert: boolean; session: SessionInfo }) {
  const remote = useRemote<{ filing: Filing | null; tokens: { id: string; path: string; shown: string[] }[] }>(`/documents/${doc.id}`);
  const fields = doc.record!.fields.filter((f) => f.type !== "items");
  const [shown, setShown] = useState<string[]>([]);
  const [reference, setReference] = useState(doc.external_ref);
  const [saved, setSaved] = useState(false);
  const act = useAction();
  const kinds = [["docx", "Word"], ["pdf", "PDF"], ["md", "Markdown"]] as const;
  const filing = remote.data?.filing;
  const whose = filing && (
    <Card title="صاحب المستند">
      <WhoseFile key={filing.state + filing.subject?.id} document_id={doc.id} filing={filing} can_write={session.can_write} onDone={() => void remote.reload()} />
      {filing.payment && <PaymentOf payment={filing.payment} />}
    </Card>
  );
  if (convert)
    return (
      <>
        {whose}
        <section className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-4">
          <h2 className="text-heading font-bold">تنزيل النص</h2>
          <div className="grid grid-cols-3 gap-2">
            {kinds.map(([kind, name]) => <Button key={kind} kind="secondary" disabled={act.busy}
              onClick={() => void act.run(() => download(`/documents/${doc.id}/export?as_file=${kind}`, `document-${doc.number}.${kind}`))}>{name}</Button>)}
          </div>
          <Problem>{act.error}</Problem>
        </section>
      </>
    );
  return (
    <>
      {whose}
      {session.tenant.kind === "organisation" && session.can_write && (
        <form className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-4" onSubmit={(e) => {
          e.preventDefault();
          void act.run(async () => { await api(`/records/${doc.record!.id}/reference`, { method: "POST", body: { external_ref: reference } }); setSaved(true); });
        }}>
          <Input label="رقمه في نظامكم" dir="ltr" maxLength={120} value={reference} onChange={(e) => { setReference(e.target.value); setSaved(false); }}
            hint={saved ? "حُفظ." : "يربط هذا السجل بسجلكم، ويُبحث به."} />
          <Button type="submit" kind="secondary" disabled={act.busy}>حفظ الرقم</Button>
        </form>
      )}
      {session.tenant.kind === "organisation" && decides(session) && (
        <section className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-4">
          <h2 className="text-heading font-bold">رمز التحقق</h2>
          <p className="text-small text-ink-muted">صفحة عامة تعرض ما تختاره فقط، لمن معه الرابط. إلغاء الرمز يوقفها فوراً.</p>
          {remote.data?.tokens.map((t) => (
            <div key={t.id} className="flex flex-col gap-2">
              <CopyText label="رابط التحقق" text={location.origin + t.path}
                hint={`يعرض: ${fields.filter((f) => t.shown.includes(f.key)).map((f) => f.label).join("، ")}`} />
              <QrPicture text={location.origin + t.path} name={`verify-${doc.number}`} />
              <Button kind="danger" disabled={act.busy} onClick={() => void act.run(async () => {
                await api(`/tokens/${t.id}/revoke`, { method: "POST" }); await remote.reload(); })}>إلغاء الرمز</Button>
            </div>
          ))}
          <fieldset><legend className="text-small font-medium">ما يظهر في الصفحة</legend>
            {fields.filter((f) => f.value).map((f) => (
              <Checkbox key={f.key} checked={shown.includes(f.key)}
                onChange={(e) => setShown(e.target.checked ? [...shown, f.key] : shown.filter((k) => k !== f.key))}>{f.label}</Checkbox>))}
          </fieldset>
          <Button kind="secondary" disabled={!shown.length || act.busy} onClick={() => void act.run(async () => {
            await api(`/records/${doc.record!.id}/tokens`, { method: "POST", body: { shown } });
            setShown([]);
            await remote.reload();
          })}>إنشاء رمز</Button>
        </section>
      )}
      <Problem>{act.error}</Problem>
    </>
  );
}
