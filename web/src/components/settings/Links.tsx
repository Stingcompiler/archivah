"use client";

import { useState } from "react";
import { has } from "@/lib/access";
import { api } from "@/lib/api";
import { useSession } from "@/lib/hooks";
import { useAction, useRemote } from "@/lib/remote";
import { dateTime } from "@/lib/text";
import { CopyText } from "../CopyText";
import { Button, Card, Checkbox, Confirm, Input, Problem, Skeleton } from "../ui";

interface Key { id: string; name: string; starts_with: string; can_read_transactions: boolean; can_read_documents: boolean; last_used_at: string | null }
interface Hooks {
  endpoints: { id: string; url: string; events: string[] }[];
  failed: { id: string; event: string; answer: string; tries: number; at: string }[];
}
const EVENTS: Record<string, string> = {
  "claim.confirmed": "اعتُمدت مطالبة", "claim.rejected": "رُفضت مطالبة", "claim.needs_review": "مطالبة تحتاج مراجعة",
  "claim.reversed": "أُلغي اعتماد مطالبة", "record.approved": "اعتُمد سجل مستند", "batch.completed": "اكتملت دفعة مستندات",
};

export function Keys() {
  const { data, error, reload } = useRemote<{ keys: Key[] }>("/keys");
  const [name, setName] = useState("");
  const [rows, setRows] = useState(false);
  const [papers, setPapers] = useState(false);
  const session = useSession();
  const [made, setMade] = useState<string>();
  const [ending, setEnding] = useState<Key>();
  const add = useAction(), end = useAction();
  return (
    <>
      <Card title="مفتاح جديد">
        <p>يستعمله نظامكم ليرسل المطالبات والمستندات ويقرأ نتائجها.</p>
        <form className="flex flex-col gap-4 md:items-start" onSubmit={(e) => {
          e.preventDefault();
          void add.run(async () => {
            setMade((await api<{ key: string }>("/keys", { method: "POST", body: { name, can_read_transactions: rows, can_read_documents: papers } })).key);
            setName(""); setRows(false); setPapers(false);
            await reload();
          });
        }}>
          <Input label="اسم النظام" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          <Checkbox checked={rows} onChange={(e) => setRows(e.target.checked)}>يقرأ حركات كشف الحساب أيضاً</Checkbox>
          {session && has(session, "documents") && (
            <Checkbox checked={papers} onChange={(e) => setPapers(e.target.checked)}>يقرأ سجلات المستندات المعتمدة أيضاً</Checkbox>)}
          <Problem>{add.error}</Problem>
          <Button type="submit" busy={add.busy}>إنشاء المفتاح</Button>
        </form>
        {made && <CopyText label="المفتاح" text={made} hint="انسخه الآن إلى نظامكم. لن يظهر مرة أخرى." />}
      </Card>
      <Card title="المفاتيح العاملة">
        <Problem>{error}</Problem>
        {!data ? !error && <Skeleton rows={1} /> : !data.keys.length && <p className="text-ink-muted">لا مفاتيح.</p>}
        <ul className="flex flex-col">
          {data?.keys.map((k) => (
            <li key={k.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-2">
              <span><span className="block font-medium">{k.name}</span><span className="block text-small text-ink-muted"><bdi dir="ltr">{k.starts_with}…</bdi>
                {" · "}{k.last_used_at ? `آخر استعمال ${dateTime(k.last_used_at)}` : "لم يُستعمل"}{k.can_read_transactions && " · يقرأ الحركات"}{k.can_read_documents && " · يقرأ المستندات"}</span></span>
              <Button kind="danger" onClick={() => setEnding(k)}>إلغاء</Button>
            </li>
          ))}
        </ul>
      </Card>
      {ending && (
        <Confirm title="إلغاء المفتاح" action="إلغاء المفتاح" danger busy={end.busy} error={end.error} onClose={() => setEnding(undefined)}
          onYes={() => void end.run(async () => { await api(`/keys/${ending.id}/revoke`, { method: "POST" }); setEnding(undefined); await reload(); })}>
          <p>يتوقف {ending.name} عن العمل فوراً، ولا يعود هذا المفتاح.</p>
        </Confirm>
      )}
    </>
  );
}

export function Webhooks() {
  const { data, error, reload } = useRemote<Hooks>("/webhooks");
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState<string[]>(["claim.confirmed", "claim.rejected"]);
  const [secret, setSecret] = useState<string>();
  const add = useAction(), act = useAction();
  return (
    <>
      <Card title="عنوان إشعارات جديد">
        <p>يرسل أرشيفه إلى نظامكم رسالة موقّعة عند كل حدث تختاره.</p>
        <form className="flex flex-col gap-4 md:items-start" onSubmit={(e) => {
          e.preventDefault();
          void add.run(async () => {
            setSecret((await api<{ secret: string }>("/webhooks", { method: "POST", body: { url, events } })).secret);
            setUrl("");
            await reload();
          });
        }}>
          <Input label="العنوان" required dir="ltr" type="url" maxLength={500} placeholder="https://" value={url} onChange={(e) => setUrl(e.target.value)} />
          <fieldset><legend className="text-small font-medium">الأحداث</legend>
            {Object.entries(EVENTS).map(([value, label]) => (
              <Checkbox key={value} checked={events.includes(value)}
                onChange={(e) => setEvents(e.target.checked ? [...events, value] : events.filter((x) => x !== value))}>{label}</Checkbox>
            ))}
          </fieldset>
          <Problem>{add.error}</Problem>
          <Button type="submit" busy={add.busy} disabled={!events.length}>إضافة</Button>
        </form>
        {secret && <CopyText label="سر التوقيع" text={secret} hint="به يتحقق نظامكم أن الرسالة منا. لن يظهر مرة أخرى." />}
      </Card>
      <Card title="العناوين العاملة">
        <Problem>{error ?? act.error}</Problem>
        {!data ? !error && <Skeleton rows={1} /> : !data.endpoints.length && <p className="text-ink-muted">لا عناوين.</p>}
        <ul className="flex flex-col">
          {data?.endpoints.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-2">
              <span className="min-w-0"><bdi dir="ltr" className="block break-all font-medium">{e.url}</bdi>
                <span className="block text-small text-ink-muted">{e.events.map((x) => EVENTS[x] ?? x).join("، ")}</span></span>
              <Button kind="danger" disabled={act.busy} onClick={() => void act.run(async () => {
                await api(`/webhooks/${e.id}/close`, { method: "POST" }); await reload(); })}>إيقاف</Button>
            </li>
          ))}
        </ul>
      </Card>
      {Boolean(data?.failed.length) && (
        <Card title="رسائل لم تصل">
          <ul className="flex flex-col">
            {data!.failed.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-2">
                <span><span className="block font-medium">{EVENTS[d.event] ?? d.event}</span>
                  <span className="block text-small text-ink-muted">{dateTime(d.at)} · {d.tries} محاولة · <bdi dir="ltr">{d.answer}</bdi></span></span>
                <Button kind="secondary" disabled={act.busy} onClick={() => void act.run(async () => {
                  await api(`/webhooks/deliveries/${d.id}/retry`, { method: "POST" }); await reload(); })}>أعد الإرسال</Button>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}
