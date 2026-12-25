"use client";

import { ChevronLeft } from "lucide-react";
import Link from "next/link";
import type { ComponentType } from "react";
import { AppShell } from "@/components/AppShell";
import { Accounts } from "@/components/settings/Accounts";
import { Keys, Webhooks } from "@/components/settings/Links";
import { Members } from "@/components/settings/Members";
import { Organisation, PayerPage } from "@/components/settings/Organisation";
import { Payers } from "@/components/settings/Payers";
import { EmptyState, PageTitle } from "@/components/ui";
import { has } from "@/lib/access";
import { useParam, useSession } from "@/lib/hooks";

const PARTS: Record<string, { title: string; hint: string; Part: ComponentType; unit?: string }> = {
  organisation: { title: "المؤسسة والمطابقة", hint: "الاسم، والاعتماد التلقائي، ومدد البحث والحجز", Part: Organisation },
  accounts: { title: "الحسابات البنكية", hint: "الحسابات التي تُرفع كشوفها", Part: Accounts, unit: "payments" },
  payers: { title: "الدافعون", hint: "قائمة الطلاب أو العملاء بأرقامهم", Part: Payers, unit: "payments" },
  members: { title: "الأعضاء", hint: "الدعوات والصلاحيات", Part: Members },
  page: { title: "صفحة الدافع", hint: "رابط يُدخل فيه الدافع سداده بنفسه", Part: PayerPage, unit: "payments" },
  keys: { title: "مفاتيح الربط", hint: "لأنظمتكم التي ترسل وتقرأ", Part: Keys },
  webhooks: { title: "الإشعارات الصادرة", hint: "رسائل إلى نظامكم عند كل حدث", Part: Webhooks },
};

function Settings() {
  const session = useSession();
  const part = useParam("part");
  if (!session) return null;
  if (session.role !== "admin") return <EmptyState>الإعدادات لمدير المؤسسة.</EmptyState>;
  const chosen = PARTS[part];
  if (chosen) return <><PageTitle back="/settings/">{chosen.title}</PageTitle><chosen.Part /></>;
  return (
    <>
      <PageTitle back="/more/">إعدادات المؤسسة</PageTitle>
      <ul className="grid gap-3 lg:grid-cols-2">
        {Object.entries(PARTS).filter(([, p]) => !p.unit || has(session, p.unit)).map(([key, p]) => (
          <li key={key}>
            <Link href={`/settings/?part=${key}`} className="flex min-h-touch items-center justify-between gap-3 rounded-lg border border-line bg-surface p-4 hover:bg-surface-subtle">
              <span><span className="block font-medium">{p.title}</span><span className="block text-small text-ink-muted">{p.hint}</span></span>
              <ChevronLeft size={20} aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}

export default function Page() {
  return <AppShell><Settings /></AppShell>;
}
