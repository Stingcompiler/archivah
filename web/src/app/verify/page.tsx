"use client";

import { useEffect, useState } from "react";
import { Entrance } from "@/components/Entrance";
import { Facts, Problem, Skeleton } from "@/components/ui";
import { api, reasonOf } from "@/lib/api";

interface Answer { tenant: string; fields: { label: string; value: string }[]; statement: string }

/** Public. The code is after "#", so no server log keeps it, and the answer is asked for every time (D22). */
export default function Verify() {
  const [answer, setAnswer] = useState<Answer>();
  const [problem, setProblem] = useState<string>();
  useEffect(() => {
    const ask = () => {
      const token = location.hash.slice(1);
      setAnswer(undefined);
      setProblem(token ? undefined : "الرابط ناقص. افتحه كاملاً كما وصلك.");
      if (token) api<Answer>("/public/verify", { method: "POST", body: { token } })
        .then(setAnswer, (why) => setProblem(reasonOf(why, "التحقق يحتاج اتصالاً. تحقق من الشبكة ثم أعد فتح الرابط.")));
    };
    ask();
    addEventListener("hashchange", ask);
    return () => removeEventListener("hashchange", ask);
  }, []);
  return (
    <Entrance>
      <Problem>{problem}</Problem>
      {!answer ? !problem && <Skeleton rows={1} /> : (
        <section className="flex flex-col gap-4 rounded-lg border border-line bg-surface p-4">
          <h2 className="text-title font-bold">{answer.tenant}</h2>
          <Facts rows={answer.fields.map((f) => [f.label, <bdi key={f.label}>{f.value}</bdi>])} />
          <p className="text-small text-ink-muted">{answer.statement}</p>
        </section>
      )}
    </Entrance>
  );
}
