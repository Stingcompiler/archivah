"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { useAction, useRemote } from "@/lib/remote";
import type { Account } from "@/lib/types";
import { Button, Card, Input, Problem, Select, Skeleton, StatusTag } from "../ui";

export function AddAccount({ onAdded }: { onAdded: () => void }) {
  const [bank, setBank] = useState("");
  const [number, setNumber] = useState("");
  const [holder, setHolder] = useState("");
  const [currency, setCurrency] = useState("SDG");
  const { busy, error, run } = useAction();
  return (
    <form className="grid items-start gap-4 md:grid-cols-2" onSubmit={(e) => {
      e.preventDefault();
      void run(async () => {
        await api("/accounts", { method: "POST", body: { bank, number, holder, currency } });
        setBank(""); setNumber(""); setHolder("");
        onAdded();
      });
    }}>
      <Input label="البنك" required maxLength={120} value={bank} onChange={(e) => setBank(e.target.value)} hint="مثل: بنك الخرطوم" />
      <Input label="رقم الحساب" required maxLength={60} dir="ltr" value={number} onChange={(e) => setNumber(e.target.value)} />
      <Input label="اسم صاحب الحساب" maxLength={200} value={holder} onChange={(e) => setHolder(e.target.value)} hint="يظهر للدافع ليتأكد من الحساب." />
      <Select label="العملة" value={currency} onChange={(e) => setCurrency(e.target.value)}>
        <option value="SDG">جنيه سوداني</option><option value="USD">دولار</option><option value="SAR">ريال سعودي</option>
        <option value="AED">درهم إماراتي</option><option value="EGP">جنيه مصري</option>
      </Select>
      <div className="flex flex-col gap-2 md:col-span-2 md:items-start"><Problem>{error}</Problem><Button type="submit" busy={busy}>إضافة الحساب</Button></div>
    </form>
  );
}

export function Accounts() {
  const { data, error, reload } = useRemote<{ accounts: Account[] }>("/accounts");
  const act = useAction();
  return (
    <>
      <Card title="الحسابات البنكية">
        <Problem>{error ?? act.error}</Problem>
        {!data ? !error && <Skeleton rows={1} /> : !data.accounts.length ? <p className="text-ink-muted">لا حسابات بعد.</p> : (
          <ul className="flex flex-col">
            {data.accounts.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-2">
                <span><span className="block font-medium">{a.bank} · {a.currency}</span>
                  <span className="block text-small text-ink-muted"><bdi dir="ltr">{a.number}</bdi>{a.holder && ` · ${a.holder}`}</span></span>
                <span className="flex items-center gap-3">
                  {!a.active && <StatusTag tone="neutral">موقوف</StatusTag>}
                  <Button kind="secondary" disabled={act.busy} onClick={() => void act.run(async () => {
                    await api(`/accounts/${a.id}/active`, { method: "POST", body: { active: !a.active } });
                    await reload();
                  })}>{a.active ? "إيقاف" : "تشغيل"}</Button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="حساب جديد"><AddAccount onAdded={() => void reload()} /></Card>
    </>
  );
}
