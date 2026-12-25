"use client";

import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { currencyName, money } from "@/lib/money";

export const MoneyValue = ({ minor, currency = "SDG", strong = false }: { minor: number; currency?: string; strong?: boolean }) => (
  <span className={`figures whitespace-nowrap ${strong ? "font-semibold" : ""}`}>
    <bdi dir="ltr">{money(minor)}</bdi> <span className="text-small">{currencyName(currency)}</span>
  </span>
);

export function ReferenceNumber({ value, copy = false }: { value: string; copy?: boolean }) {
  const [copied, setCopied] = useState(false);
  if (!copy) return <bdi dir="ltr" className="figures break-all">{value}</bdi>;
  return (
    <button type="button" className="inline-flex min-h-touch items-center gap-2 text-link"
      aria-label={copied ? "نُسخ الرقم" : `انسخ رقم العملية ${value}`}
      onClick={() => void navigator.clipboard.writeText(value).then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      }, () => {})}>
      <bdi dir="ltr" className="figures break-all">{value}</bdi>
      {copied ? <Check size={20} aria-hidden /> : <Copy size={20} aria-hidden />}
    </button>
  );
}

/** In the claim, in the statement, and what is between them. */
export function DiffStrip({ claimed, found, currency }: { claimed: number; found: number; currency: string }) {
  const apart = found - claimed;
  return (
    <dl className="grid grid-cols-1 gap-2 md:grid-cols-3">
      {[["في المطالبة", claimed], ["المختار من الكشف", found], ["الفرق", apart]].map(([name, value], i) => (
        <div key={name} className={`rounded-md p-3 ${i === 2 && apart ? "bg-warn-bg text-warn" : "bg-surface-subtle"}`}>
          <dt className="text-caption">{name}</dt>
          <dd><MoneyValue minor={value as number} currency={currency} strong /></dd>
        </div>
      ))}
    </dl>
  );
}
