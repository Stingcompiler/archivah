"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Skeleton } from "@/components/ui";
import { homeOf } from "@/lib/access";
import { useSession } from "@/lib/hooks";

/** Opens the first thing this person works on. */
export default function Home() {
  const session = useSession();
  const router = useRouter();
  useEffect(() => { if (session !== undefined) router.replace(session ? homeOf(session) : "/login/"); }, [session, router]);
  return <main className="p-gutter"><Skeleton /></main>;
}
