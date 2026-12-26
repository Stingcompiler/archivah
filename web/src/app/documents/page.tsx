"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { AddUnsorted } from "@/components/AddUnsorted";
import { AppShell } from "@/components/AppShell";
import { Button, ButtonLink, DataTable, Dialog, EmptyState, Input, More, OfflineNotice, PageTitle, Problem, Select, Skeleton,
         StatusTag } from "@/components/ui";
import { api } from "@/lib/api";
import { type Batch, type Template, typeOf } from "@/lib/batches";
import { useOnline, useSession } from "@/lib/hooks";
import { useAction, usePages, useRemote } from "@/lib/remote";
import { dateTime } from "@/lib/text";
import { uuid7 } from "@/lib/uuid7";

const done = (b: Batch) => b.approved + b.rejected;
const Tag = ({ b }: { b: Batch }) => (b.status === "completed" ? <StatusTag tone="ok">مكتملة</StatusTag>
  : b.to_review ? <StatusTag tone="warn">{b.to_review} للمراجعة</StatusTag>
  : b.reading ? <StatusTag tone="neutral">قيد القراءة</StatusTag> : <StatusTag tone="neutral">مفتوحة</StatusTag>);

function NewBatch({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const admin = useSession()?.role === "admin";
  const { data, error } = useRemote<{ templates: Template[] }>("/templates", true);
  const [name, setName] = useState("");
  const [template, setTemplate] = useState("");
  const [key] = useState(uuid7); // pressing twice makes one batch
  const act = useAction();
  const chosen = template || data?.templates[0]?.id || "mixed";
  return (
    <Dialog title="دفعة جديدة" onClose={onClose}>
      <form className="flex flex-col gap-4" onSubmit={(e) => {
        e.preventDefault();
        void act.run(async () => {
          const made = await api<Batch>("/batches", { method: "POST", key, body: {
            name: name.trim(), ...(chosen === "convert" || chosen === "mixed" ? { mode: chosen } : { mode: "extract", template_id: chosen }) } });
          router.push(`/documents/batch/?id=${made.id}`);
        });
      }}>
        <Input label="اسم الدفعة" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} hint="مثل: استمارات سبتمبر" />
        <Select label="نوع المستندات" value={chosen} onChange={(e) => setTemplate(e.target.value)}
          hint={chosen === "convert" ? "يُحوّل المستند إلى نص تراجعه صفحة بصفحة، ثم يُنزّل Word أو PDF."
            : chosen === "mixed" ? "يُقترح نوع كل مستند من كلماته، وتصححه إن أخطأ." : "تُستخرج حقول القالب من كل مستند."}>
          {data?.templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          <option value="mixed">أنواع مختلفة، تُقترح لكل مستند</option>
          <option value="convert">تحويل إلى نص، بلا قالب</option>
        </Select>
        {data && !data.templates.length && admin && <ButtonLink kind="text" href="/templates/">أضف قالباً لاستخراج الحقول</ButtonLink>}
        <Problem>{act.error ?? error}</Problem>
        <div className="flex flex-col gap-2 lg:flex-row">
          <Button type="submit" busy={act.busy}>إنشاء</Button><Button kind="secondary" onClick={onClose}>رجوع</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Documents() {
  const session = useSession();
  const online = useOnline();
  const page = usePages<Batch>("/batches", "batches", true);
  const [adding, setAdding] = useState(false);
  if (!session) return null;
  return (
    <>
      <PageTitle action={session.can_write && <Button kind="secondary" disabled={!online} onClick={() => setAdding(true)}>دفعة جديدة</Button>}>المستندات</PageTitle>
      {page.from && <OfflineNotice>بلا اتصال. يمكنك التصوير في دفعة مفتوحة، ومراجعة ما نزّلته منها. إنشاء دفعة يحتاج اتصالاً.</OfflineNotice>}
      {session.can_write && <AddUnsorted />}
      <Problem>{page.error}</Problem>
      {!page.rows ? page.busy && <Skeleton /> : !page.rows.length ? (
        <EmptyState>لا دفعات بعد. ما تضيفه اليوم يجتمع في دفعة واحدة تراجعها. وللمستندات الكثيرة من نوع واحد أنشئ دفعة باسمها.</EmptyState>
      ) : (
        <DataTable label="الدفعات" rows={page.rows} id={(b) => b.id} href={(b) => `/documents/batch/?id=${b.id}`}
          heads={["الدفعة", "النوع", "المستندات", "أُنجز", "أُنشئت", "الحالة"]}
          cells={(b) => [b.name, typeOf(b), b.documents_total, done(b), dateTime(b.created_at), <Tag key="t" b={b} />]}
          card={(b) => (
            <>
              <span className="flex items-start justify-between gap-3"><span className="min-w-0 break-words font-medium">{b.name}</span><Tag b={b} /></span>
              <span>{typeOf(b)} · أُنجز {done(b)} من {b.documents_total}</span>
              <span className="text-small text-ink-muted">{dateTime(b.created_at)}</span>
            </>
          )} />
      )}
      <More next={page.next} busy={page.loadingMore} onMore={() => void page.loadMore()} />
      {adding && <NewBatch onClose={() => setAdding(false)} />}
    </>
  );
}

export default function Page() {
  return <AppShell><Documents /></AppShell>;
}
