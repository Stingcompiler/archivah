import type { Metadata } from "next";
import { Skeleton } from "@/components/ui";
import { contact } from "@/landing/contact";
import { beforePaint } from "@/landing/before-paint";
import { Enter } from "@/landing/Enter";
import { Landing } from "@/landing/Landing";
import "@/landing/landing.css";

export const metadata: Metadata = {
  title: "أرشيفه: مطابقة المدفوعات وأرشفة المستندات",
  description: "يقارن إشعارات التحويل بكشف الحساب حركةً بحركة، ويحوّل الاستمارات والشهادات والفواتير إلى سجلات تبحث فيها.",
};

/** The public page. Whoever is signed in, or opens the installed app, passes straight to their work. */
export default function Home() {
  return (
    <>
      <script dangerouslySetInnerHTML={{ __html: beforePaint }} />
      <Enter />
      <div className="landing-wait p-gutter"><Skeleton /></div>
      <Landing contact={contact} />
    </>
  );
}
