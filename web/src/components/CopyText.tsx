"use client";

import { useState } from "react";
import { Button, Input } from "./ui";

/** Something shown once, to be taken now. */
export function CopyText({ label, text, hint }: { label: string; text: string; hint?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div role="status" className="flex flex-col gap-3 rounded-lg bg-brand-tint p-4">
      <Input label={label} readOnly dir="ltr" value={text} hint={hint} onFocus={(e) => e.target.select()} />
      <Button kind="secondary" onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true), () => {})}>
        {copied ? "نُسخ" : "نسخ"}
      </Button>
    </div>
  );
}
