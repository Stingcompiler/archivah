"use client";

import { AppShell } from "@/components/AppShell";
import { type Imported, StatementResult } from "@/components/Statement";
import { Card, EmptyState, PageTitle, Problem, Skeleton } from "@/components/ui";
import { useParam } from "@/lib/hooks";
import { useRemote } from "@/lib/remote";

function Statement() {
  const id = useParam("id");
  const { data, error, missing } = useRemote<Imported>(id ? `/statements/${id}` : null);
  return (
    <>
      <PageTitle back="/statements/">نتيجة الكشف</PageTitle>
      <Problem>{!missing && error}</Problem>
      {data ? <Card><StatementResult first={data} /></Card>
        : missing || !id ? <EmptyState>هذا الكشف غير موجود.</EmptyState> : !error && <Skeleton />}
    </>
  );
}

export default function Page() {
  return <AppShell><Statement /></AppShell>;
}
