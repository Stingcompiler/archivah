"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { roles } from "@/lib/labels";
import { useAction, useRemote } from "@/lib/remote";
import { dateTime } from "@/lib/text";
import { CopyText } from "../CopyText";
import { Button, Card, Input, Problem, Select, Skeleton, StatusTag } from "../ui";

interface Member { id: string; name: string; login: string; role: string; active: boolean; me: boolean }
interface Invitation { id: string; name: string; login: string; role: string; expires_at: string }

const WHAT: Record<string, string> = {
  admin: "كل شيء، ومنه الإعدادات والأعضاء.",
  finance: "يرفع الكشوف ويعتمد المطالبات ويراجع المستندات.",
  entry: "يُدخل المطالبات ويصوّر المستندات ويراجعها. لا يرى كشف الحساب.",
  reviewer: "يطّلع على كل شيء ولا يغيّر.",
};

export function Invite({ onSent }: { onSent: () => void }) {
  const [form, setForm] = useState({ name: "", login: "", role: "finance" });
  const [link, setLink] = useState<{ url: string; name: string }>();
  const { busy, error, run } = useAction();
  return (
    <div className="flex flex-col gap-4">
      <form className="grid items-start gap-4 md:grid-cols-2" onSubmit={(e) => {
        e.preventDefault();
        void run(async () => {
          const { path } = await api<{ path: string }>("/members", { method: "POST", body: form });
          setLink({ url: location.origin + path, name: form.name });
          setForm({ ...form, name: "", login: "" });
          onSent();
        });
      }}>
        <Input label="الاسم" required maxLength={200} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <Input label="البريد الإلكتروني أو رقم الهاتف" required maxLength={254} dir="ltr" autoCapitalize="none" value={form.login}
          onChange={(e) => setForm({ ...form, login: e.target.value })} hint="يدخل به إلى التطبيق." />
        <Select label="الصلاحية" value={form.role} hint={WHAT[form.role]} onChange={(e) => setForm({ ...form, role: e.target.value })}>
          {Object.entries(roles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
        <div className="flex flex-col gap-2 md:col-span-2 md:items-start"><Problem>{error}</Problem><Button type="submit" busy={busy}>إنشاء رابط الدعوة</Button></div>
      </form>
      {link && <CopyText label={`رابط دعوة ${link.name}`} text={link.url} hint="أرسله إليه بنفسك. يعمل مرة واحدة، ولن يظهر هنا مرة أخرى." />}
    </div>
  );
}

export function Members() {
  const { data, error, reload } = useRemote<{ members: Member[]; invitations: Invitation[] }>("/members");
  const act = useAction();
  const change = (m: Member, more: Partial<Member>) => act.run(async () => {
    await api(`/members/${m.id}`, { method: "POST", body: { role: m.role, active: m.active, ...more } });
    await reload();
  });
  return (
    <>
      <Card title="دعوة عضو"><Invite onSent={() => void reload()} /></Card>
      <Card title="الأعضاء">
        <Problem>{error ?? act.error}</Problem>
        {!data && !error && <Skeleton rows={1} />}
        <ul className="flex flex-col">
          {data?.members.map((m) => (
            <li key={m.id} className="flex flex-col gap-3 border-t border-line py-3 md:flex-row md:items-end md:justify-between">
              <span className="min-w-0"><span className="block font-medium">{m.name} {!m.active && <StatusTag tone="neutral">موقوف</StatusTag>}</span>
                <bdi dir="ltr" className="block break-all text-small text-ink-muted">{m.login}</bdi></span>
              {m.me ? <span className="text-small text-ink-muted">{roles[m.role]} · أنت</span> : (
                <span className="flex flex-wrap items-end gap-3">
                  <Select label={`صلاحية ${m.name}`} value={m.role} disabled={act.busy} onChange={(e) => void change(m, { role: e.target.value })}>
                    {Object.entries(roles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </Select>
                  <Button kind={m.active ? "danger" : "secondary"} disabled={act.busy} onClick={() => void change(m, { active: !m.active })}>
                    {m.active ? "إيقاف" : "تشغيل"}</Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      </Card>
      {Boolean(data?.invitations.length) && (
        <Card title="دعوات لم تُستعمل">
          <ul className="flex flex-col">
            {data!.invitations.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-2">
                <span className="min-w-0"><span className="block font-medium">{i.name} · {roles[i.role]}</span>
                  <span className="block text-small text-ink-muted">تنتهي {dateTime(i.expires_at)}</span></span>
                <Button kind="danger" disabled={act.busy} onClick={() => void act.run(async () => {
                  await api(`/invitations/${i.id}/cancel`, { method: "POST" });
                  await reload();
                })}>إلغاء الدعوة</Button>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}
