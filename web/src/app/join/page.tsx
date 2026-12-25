"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Entrance } from "@/components/Entrance";
import { Button, Input, Problem, Skeleton } from "@/components/ui";
import { homeOf } from "@/lib/access";
import { api, reasonOf } from "@/lib/api";
import { signIn } from "@/lib/session";
import { useAction } from "@/lib/remote";

interface Offer { tenant: string; name: string; login: string }

/** The token is after "#", so it is never sent as part of an address and no log keeps it. */
export default function Join() {
  const router = useRouter();
  const [token, setToken] = useState("");
  const [offer, setOffer] = useState<Offer>();
  const [problem, setProblem] = useState<string>();
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();

  useEffect(() => {
    const found = location.hash.slice(1);
    setToken(found);
    void (async () => {
      if (!found) return setProblem("الرابط ناقص. افتحه كاملاً كما وصلك.");
      try {
        setOffer(await api<Offer>("/public/invitations/accept", { method: "POST", body: { token: found } }));
      } catch (why) {
        setProblem(reasonOf(why));
      }
    })();
  }, []);

  const join = () => run(async () => {
    const { login, tenant_id } = await api<{ login: string; tenant_id: string }>("/public/invitations/accept", {
      method: "POST", body: { token, password } });
    router.replace(homeOf(await signIn(login, password, tenant_id)));
  });

  return (
    <Entrance>
      <Problem>{problem}</Problem>
      {!offer ? !problem && <Skeleton rows={1} /> : (
        <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void join(); }}>
          <h2 className="text-title font-bold">أهلاً {offer.name}</h2>
          <p>دعوة للعمل في {offer.tenant}. تدخل بهذا الاسم: <bdi dir="ltr" className="font-medium">{offer.login}</bdi></p>
          <input type="text" name="username" autoComplete="username" value={offer.login} readOnly hidden />
          <Input label="كلمة المرور" type="password" required dir="ltr" value={password} minLength={10}
            hint="إن كان لك حساب بهذا الاسم فاكتب كلمة مروره. وإلا فاختر واحدة من 10 أحرف على الأقل."
            autoComplete="current-password" onChange={(e) => setPassword(e.target.value)} />
          <Problem>{error}</Problem>
          <Button type="submit" busy={busy} full>انضمام</Button>
        </form>
      )}
    </Entrance>
  );
}
