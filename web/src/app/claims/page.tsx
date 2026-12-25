"use client";

import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ClaimTag } from "@/components/ClaimTag";
import { MoneyValue, ReferenceNumber } from "@/components/money";
import { SyncTag } from "@/components/SyncTag";
import { Banner, Button, ButtonLink, Confirm, DataTable, EmptyState, FilterChips, Input, More, OfflineNotice, PageTitle, Problem,
         Skeleton } from "@/components/ui";
import { decides, seesAll } from "@/lib/access";
import { api } from "@/lib/api";
import type { Claim, SessionInfo } from "@/lib/db";
import { useMyClaims, useOutbox, useSession } from "@/lib/hooks";
import { reasons } from "@/lib/labels";
import { useAction, usePages, useRemote } from "@/lib/remote";
import { dateOnly, dateTime } from "@/lib/text";

const LISTS = [["review", "للمراجعة"], ["matched", "مطابق"], ["awaiting", "بانتظار الكشف"], ["confirmed", "معتمد"],
               ["ended", "مرفوض وملغى"]] as const;
type List = (typeof LISTS)[number][0];
const EMPTY: Record<List, string> = {
  review: "لا شيء للمراجعة. ما لا يطابق الكشف يظهر هنا مع سببه.",
  matched: "لا مطالبات مطابقة بانتظار اعتمادك.",
  awaiting: "لا مطالبات بانتظار كشف.",
  confirmed: "لا مطالبات معتمدة بعد.",
  ended: "لا مطالبات مرفوضة أو ملغاة.",
};
interface Listed { claims: Claim[]; next: string | null; counts?: Record<List, number>; reasons?: Record<string, number> }

const Row = ({ claim, tag }: { claim: Claim; tag?: React.ReactNode }) => (
  <>
    <span className="flex items-start justify-between gap-3">
      <span className="min-w-0 break-words font-medium">{claim.payer_name}</span>{tag ?? <ClaimTag claim={claim} />}
    </span>
    <span className="flex flex-wrap items-baseline justify-between gap-x-3">
      <MoneyValue minor={claim.amount} currency={claim.currency} strong /><ReferenceNumber value={claim.reference} />
    </span>
    <span className="text-small text-ink-muted">{dateOnly(claim.paid_on)}{claim.purpose && ` · ${claim.purpose}`}</span>
  </>
);

/** Entered on this device or by this person: everything for an entry clerk, only what waits for others. */
function Mine({ waitingOnly }: { waitingOnly: boolean }) {
  const claims = useMyClaims();
  const outbox = useOutbox();
  if (!claims || !outbox) return waitingOnly ? null : <Skeleton />;
  const onTheWay = new Map(outbox.map((i) => [i.entity_id, i.state === "waiting" ? "local" as const : i.state]));
  const shown = waitingOnly ? claims.filter((c) => onTheWay.has(c.id)) : claims;
  if (!shown.length)
    return waitingOnly ? null
      : <EmptyState>لا مطالبات بعد. صوّر إشعار السداد أو أدخله، ويُرفع عند الاتصال.</EmptyState>;
  return (
    <section className="flex flex-col gap-3" aria-label={waitingOnly ? "لم تُرفع بعد" : "مطالباتي"}>
      {waitingOnly && <h2 className="text-heading font-bold">لم تُرفع بعد</h2>}
      <ul className="grid gap-3 lg:grid-cols-2" data-testid="mine">
        {shown.map((c) => {
          const state = onTheWay.get(c.id);
          return (
            <li key={c.id} className="flex flex-col gap-1 rounded-lg border border-line bg-surface p-4">
              <Row claim={c} tag={state && <SyncTag state={state} />} />
              {c.number > 0 && <span className="text-small text-ink-muted">مطالبة رقم {c.number}</span>}
              {c.note && <span className="text-small">{c.note}</span>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function ConfirmMatched({ claims, onDone }: { claims: Claim[]; onDone: () => void }) {
  const [asking, setAsking] = useState(false);
  const [left, setLeft] = useState<string>();
  const { busy, error, run } = useAction();
  const totals = new Map<string, number>();
  for (const c of claims) totals.set(c.currency, (totals.get(c.currency) ?? 0) + c.amount);
  const yes = () => run(async () => {
    const refused: { message_ar: string }[] = [];
    for (let i = 0; i < claims.length; i += 200) // the server takes 200 at a time
      refused.push(...(await api<{ left: { message_ar: string }[] }>("/claims/confirm", {
        method: "POST", body: { ids: claims.slice(i, i + 200).map((c) => c.id) } })).left);
    setAsking(false);
    setLeft(refused.length ? `بقي ${refused.length} لم يُعتمد: ${refused[0]!.message_ar}` : undefined);
    onDone();
  });
  return (
    <>
      <div className="flex flex-col gap-2 md:items-start">
        <Button onClick={() => setAsking(true)}>اعتماد المعروض ({claims.length})</Button>
        <Problem>{left}</Problem>
      </div>
      {asking && (
        <Confirm title="اعتماد المطابق" action={`اعتماد ${claims.length}`} busy={busy} error={error} onYes={() => void yes()}
          onClose={() => setAsking(false)}>
          <p>رقم العملية والمبلغ في هذه المطالبات يطابقان حركة واحدة في الكشف. تُخصص كل حركة لمطالبتها.</p>
          <p>المجموع: {[...totals].map(([currency, sum]) => <MoneyValue key={currency} minor={sum} currency={currency} strong />)}</p>
        </Confirm>
      )}
    </>
  );
}

function Inbox({ session }: { session: SessionInfo }) {
  const [list, setList] = useState<List>("review");
  const [reason, setReason] = useState("");
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setQ(typed.trim()), 400);
    return () => clearTimeout(timer);
  }, [typed]);
  const path = `/claims?${new URLSearchParams({ list, ...(reason && { reason }), ...(q && { q }) })}`;
  const page = usePages<Claim>(path, "claims", true);
  const { counts, reasons: byReason = {} } = (page.data ?? {}) as Partial<Listed>;
  return (
    <>
      <FilterChips label="القائمة" value={list} onChange={(v) => { setList(v); setReason(""); }}
        options={LISTS.map(([value, label]) => ({ value, label, count: counts?.[value] }))} />
      {list === "review" && Object.keys(byReason).length > 1 && (
        <FilterChips label="سبب المراجعة" value={reason} onChange={setReason}
          options={[{ value: "", label: "كل الأسباب" },
            ...Object.entries(byReason).map(([value, count]) => ({ value, label: reasons[value]?.[0] ?? value, count }))]} />
      )}
      <Input label="بحث برقم العملية أو اسم الدافع أو رقمه" type="search" value={typed} onChange={(e) => setTyped(e.target.value)} />
      {page.from && <OfflineNotice>بلا اتصال. هذه آخر نسخة، من {dateTime(page.from)}. الاعتماد يحتاج اتصالاً.</OfflineNotice>}
      <Problem>{page.error}</Problem>
      {list === "matched" && decides(session) && !page.from && Boolean(page.rows?.length) && (
        <ConfirmMatched claims={page.rows!} onDone={() => void page.reload()} />
      )}
      {!page.rows ? page.busy && <Skeleton /> : !page.rows.length ? (
        <EmptyState>{q ? "لا نتيجة لهذا البحث في هذه القائمة." : EMPTY[list]}</EmptyState>
      ) : (
        <DataTable label="المطالبات" rows={page.rows} id={(c) => c.id} href={(c) => `/claims/view/?id=${c.id}`}
          heads={["الدافع", "المبلغ", "رقم العملية", "التاريخ", "الغرض", "الحالة"]}
          card={(c) => <Row claim={c} />}
          cells={(c) => [c.payer_name, <MoneyValue key="m" minor={c.amount} currency={c.currency} strong />,
            <ReferenceNumber key="r" value={c.reference} />, dateOnly(c.paid_on), c.purpose, <ClaimTag key="t" claim={c} />]} />
      )}
      <More next={page.next} busy={page.loadingMore} onMore={() => void page.loadMore()} />
    </>
  );
}

function SetupBanner() {
  const { data } = useRemote<{ setup_done: boolean }>("/settings", true);
  return data && !data.setup_done ? (
    <Banner action={<ButtonLink href="/setup/" kind="secondary">أكمل الإعداد</ButtonLink>}>
      بقيت خطوات قبل أن تعمل المطابقة: الحساب البنكي، وقائمة الدافعين، وأول كشف.
    </Banner>
  ) : null;
}

function Claims() {
  const session = useSession();
  if (!session) return null;
  const all = seesAll(session);
  return (
    <>
      <PageTitle action={session.can_write && <ButtonLink href="/claims/new/">مطالبة جديدة</ButtonLink>}>
        {all ? "المطالبات" : "مطالباتي"}
      </PageTitle>
      {session.role === "admin" && <SetupBanner />}
      {session.can_write && <Mine waitingOnly={all} />}
      {all && <Inbox session={session} />}
    </>
  );
}

export default function Page() {
  return <AppShell><Claims /></AppShell>;
}
