"use client";

import { AppShell } from "@/components/AppShell";
import { ButtonLink, EmptyState, PageTitle, Problem, Skeleton } from "@/components/ui";
import type { Template } from "@/lib/batches";
import { useSession } from "@/lib/hooks";
import { useRemote } from "@/lib/remote";
import Link from "next/link";

export type Ready = Pick<Template, "name" | "fields"> & { key: string };

const Row = ({ href, name, fields }: { href: string; name: string; fields: { label: string }[] }) => (
  <li>
    <Link href={href} className="flex min-h-touch flex-col gap-1 rounded-lg border border-line bg-surface p-4 hover:bg-surface-subtle">
      <span className="font-medium">{name}</span><span className="text-small text-ink-muted">{fields.map((f) => f.label).join("، ")}</span>
    </Link>
  </li>
);

function Templates() {
  const admin = useSession()?.role === "admin";
  const { data, error } = useRemote<{ templates: Template[]; ready: Ready[] }>("/templates");
  if (admin === false) return <EmptyState>القوالب لمدير المؤسسة.</EmptyState>;
  return (
    <>
      <PageTitle back="/more/" action={<ButtonLink href="/templates/edit/">قالب جديد</ButtonLink>}>قوالب المستندات</PageTitle>
      <p>القالب قائمة الحقول التي تُستخرج من كل مستند من النوع نفسه.</p>
      <Problem>{error}</Problem>
      {!data ? !error && <Skeleton /> : (
        <>
          <h2 className="text-heading font-bold">قوالبكم</h2>
          {data.templates.length ? <ul className="grid gap-3 lg:grid-cols-2">{data.templates.map((t) => <Row key={t.id} href={`/templates/edit/?id=${t.id}`} {...t} />)}</ul>
            : <EmptyState>لا قوالب بعد. ابدأ من قالب جاهز أو من مستند عندك.</EmptyState>}
          <h2 className="text-heading font-bold">ابدأ من قالب جاهز</h2>
          <ul className="grid gap-3 lg:grid-cols-2">{data.ready.map((t) => <Row key={t.key} href={`/templates/edit/?ready=${t.key}`} name={t.name} fields={t.fields} />)}</ul>
        </>
      )}
    </>
  );
}

export default function Page() {
  return <AppShell><Templates /></AppShell>;
}
