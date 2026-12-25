"use client";

import { useEffect, useState } from "react";
import { api, reasonOf } from "@/lib/api";
import { Button, Problem } from "./ui";

/** A picture the server keeps. Links to it end after a few minutes, so it is asked for when shown. */
export function StoredPicture({ file, alt }: { file: string; alt: string }) {
  const [url, setUrl] = useState<string>();
  const [error, setError] = useState<string>();
  const [round, setRound] = useState(0);
  useEffect(() => {
    let here = true;
    setError(undefined);
    api<{ url: string }>(`/files/${file}/link`).then(
      (link) => { if (here) setUrl(link.url); },
      (why) => { if (here) setError(reasonOf(why, "الصورة تحتاج اتصالاً.")); });
    return () => { here = false; };
  }, [file, round]);
  const again = () => setRound((n) => n + 1);
  if (error) return <div className="flex flex-col items-start gap-2"><Problem>{error}</Problem><Button kind="secondary" onClick={again}>أعد المحاولة</Button></div>;
  if (!url) return <div className="h-side rounded-md bg-neutral-bg" role="status" aria-label="جارٍ التحميل" />;
  return (
    // The address changes every time and the server is the only source.
    // eslint-disable-next-line @next/next/no-img-element
    <a href={url} target="_blank" rel="noreferrer"><img src={url} alt={alt} onError={() => setError("تعذّر عرض الصورة.")}
      className="mx-auto max-h-screen max-w-full rounded-md" /></a>
  );
}

/** A picture kept on this device, for the screen that shows it. */
export function useObjectUrl(data?: ArrayBuffer, type = "image/jpeg"): string | undefined {
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    if (!data) return setUrl(undefined);
    const made = URL.createObjectURL(new Blob([data], { type }));
    setUrl(made);
    return () => URL.revokeObjectURL(made);
  }, [data, type]);
  return url;
}
