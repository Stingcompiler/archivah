"use client";

import { X, Zap, ZapOff } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { SyncBar } from "@/components/SyncBar";
import { Button, ButtonLink, Checkbox, EmptyState, FileButton, OfflineNotice, PageTitle, Problem, Skeleton } from "@/components/ui";
import { type Batch, draftOf, followBatch, inbox, setDraft } from "@/lib/batches";
import { DeviceFull, keepCapture, MOST_PAGES } from "@/lib/captures";
import { db } from "@/lib/db";
import { useParam, useSetting } from "@/lib/hooks";
import { useAction, useRemote } from "@/lib/remote";
import { createDocument } from "@/lib/sync";

function ChooseBatch() {
  const { data, from, error, busy } = useRemote<{ batches: Batch[] }>("/batches", true);
  const open = data?.batches.filter((b) => b.status === "open");
  const router = useRouter();
  const act = useAction();
  return (
    <AppShell>
      <PageTitle back="/documents/">في أي دفعة تصوّر؟</PageTitle>
      <Button busy={act.busy} onClick={() => void act.run(async () => router.push(`/capture/?batch=${await inbox()}`))}>مستندات من أي نوع</Button>
      <Problem>{act.error}</Problem>
      {from && <OfflineNotice>بلا اتصال. يمكنك التصوير الآن في دفعة أُنشئت من قبل.</OfflineNotice>}
      <Problem>{error}</Problem>
      {!open ? busy && <Skeleton /> : !open.length ? (
        <EmptyState>لا دفعة أخرى مفتوحة.</EmptyState>
      ) : (
        <ul className="flex flex-col gap-3">
          {open.map((b) => (
            <li key={b.id}><ButtonLink kind="secondary" className="w-full" href={`/capture/?batch=${b.id}`}>{b.name}</ButtonLink></li>))}
        </ul>
      )}
    </AppShell>
  );
}

type Light = MediaTrackConstraintSet & { torch?: boolean };

/** The camera fills the screen: a frame for the page, one big button, how many pages, and taking again. */
function Camera({ batch }: { batch: string }) {
  const video = useRef<HTMLVideoElement>(null);
  const track = useRef<MediaStreamTrack>(undefined);
  const [state, setState] = useState<"starting" | "ready" | "none">("starting");
  const [light, setLight] = useState<boolean>(); // undefined: this camera has none
  const [shot, setShot] = useState<{ blob: Blob; url: string }>();
  const [pages, setPages] = useState<string[]>([]);
  const [documents, setDocuments] = useState(0);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  // A document left unfinished is finished first, whatever the choice is now.
  const [alone, setAlone] = useSetting("single_page", true);
  const single = alone && !pages.length, full = pages.length >= MOST_PAGES;

  useEffect(() => { void draftOf(batch).then(setPages); void followBatch(batch); }, [batch]);
  useEffect(() => {
    let here = true;
    const media = navigator.mediaDevices;
    const start = async () => {
      if (!media?.getUserMedia) return setState("none");
      try {
        const stream = await media.getUserMedia({ audio: false, video: {
          facingMode: { ideal: "environment" }, width: { ideal: 3840 }, height: { ideal: 2160 } } });
        if (!here) return stream.getTracks().forEach((t) => t.stop());
        track.current = stream.getVideoTracks()[0];
        if ((track.current?.getCapabilities?.() as { torch?: boolean } | undefined)?.torch) setLight(false);
        video.current!.srcObject = stream;
        await video.current!.play();
        setState("ready");
      } catch {
        if (here) setState("none"); // refused, or no camera: the phone's own camera still works
      }
    };
    void start();
    return () => { here = false; track.current?.stop(); };
  }, []);
  useEffect(() => () => { if (shot) URL.revokeObjectURL(shot.url); }, [shot]);

  const take = () => {
    const from = video.current!;
    const canvas = Object.assign(document.createElement("canvas"), { width: from.videoWidth, height: from.videoHeight });
    canvas.getContext("2d")!.drawImage(from, 0, 0);
    canvas.toBlob((blob) => { if (blob) setShot({ blob, url: URL.createObjectURL(blob) }); }, "image/jpeg", 0.92);
  };
  const finish = useCallback(async (captures: string[]) => {
    await createDocument(batch, captures, { camera: true });
    setPages([]);
    setDocuments((n) => n + 1);
  }, [batch]);
  const working = useRef(false); // a second tap comes before the button is seen to be off
  const run = async (work: () => Promise<void>) => {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await work();
    } catch (why) {
      setError(why instanceof DeviceFull ? "امتلأت مساحة التطبيق على الجهاز. ارفع المنتظر ثم أكمل." : "لم يُحفظ على الجهاز. أعد المحاولة.");
    } finally {
      working.current = false;
      setBusy(false);
    }
  };
  const accept = (files: Blob[]) => run(async () => {
    for (const file of files) {
      const id = await keepCapture(file, "document");
      if (single) { await finish([id]); continue; }
      const next = [...(await draftOf(batch)), id];
      await setDraft(batch, next);
      setPages(next);
      if (next.length < MOST_PAGES) continue;
      const left = files.length - files.indexOf(file) - 1;
      if (left) setError(`بلغ المستند ${MOST_PAGES} صفحة، ولم تُضف آخر ${left} مما اخترت.`);
      break;
    }
    setShot(undefined);
  });
  const undo = () => run(async () => {
    const last = pages.at(-1)!;
    const next = pages.slice(0, -1);
    await setDraft(batch, next);
    await db.captures.delete(last);
    setPages(next);
  });
  const toggleLight = async () => {
    await track.current?.applyConstraints({ advanced: [{ torch: !light } as Light] }).then(() => setLight(!light), () => {});
  };

  return (
    <div className="on-dark flex h-dvh flex-col bg-nav text-on-nav">
      <SyncBar />
      <div className="flex items-center justify-between gap-3 px-gutter py-2">
        <Link href={`/documents/batch/?id=${batch}`} aria-label="إغلاق الكاميرا" className="flex size-12 items-center justify-center rounded-md"><X size={24} aria-hidden /></Link>
        <h1 className="text-body font-medium" role="status">{single ? `المستندات: ${documents}` : `صفحات هذا المستند: ${pages.length}`}</h1>
        {light === undefined ? <span className="size-12" /> : (
          <button type="button" aria-pressed={light} aria-label={light ? "أطفئ الفلاش" : "شغّل الفلاش"} onClick={() => void toggleLight()}
            className="flex size-12 items-center justify-center rounded-md">{light ? <Zap size={24} aria-hidden /> : <ZapOff size={24} aria-hidden />}</button>)}
      </div>
      <div className="relative min-h-0 flex-1 overflow-hidden">
        <video ref={video} playsInline muted aria-label="ما تراه الكاميرا" className={`h-full w-full object-contain ${state === "ready" && !shot ? "" : "hidden"}`} />
        {state === "ready" && !shot && <div aria-hidden className="pointer-events-none absolute inset-4 rounded-lg border-2 border-dashed border-on-nav" />}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {shot && <img src={shot.url} alt="اللقطة" className="h-full w-full object-contain" />}
        {state === "starting" && <p className="p-gutter">جارٍ فتح الكاميرا.</p>}
        {state === "none" && !shot && <p className="p-gutter">لا تتاح الكاميرا داخل التطبيق على هذا الجهاز. استعمل الزر أسفله، أو اسمح بالكاميرا من إعدادات المتصفح.</p>}
      </div>
      <div className="safe-bottom flex flex-col gap-3 bg-surface px-gutter py-3 text-ink">
        <Problem>{error}</Problem>
        {shot ? (
          <div className="grid grid-cols-2 gap-3">
            <Button kind="secondary" disabled={busy} onClick={() => setShot(undefined)}>أعد التصوير</Button>
            <Button busy={busy} onClick={() => void accept([shot.blob])}>اقبل اللقطة</Button>
          </div>
        ) : (
          <>
            {full ? <p>بلغ هذا المستند {MOST_PAGES} صفحة، وهو الحد الأعلى. أنهه، ثم صوّر الباقي مستنداً آخر.</p> : state === "ready" ? (
              <button type="button" aria-label="التقط الصفحة" onClick={take}
                className="shutter mx-auto rounded-pill border-2 border-brand bg-brand-tint p-1"><span aria-hidden className="block h-full rounded-pill bg-brand" /></button>
            ) : <FileButton kind="primary" accept="image/*" camera disabled={busy} onFiles={(f) => void accept(f)}>صوّر صفحة</FileButton>}
            {!single && pages.length > 0 && (
              <div className="grid grid-cols-2 gap-3">
                <Button kind="secondary" disabled={busy} onClick={() => void undo()}>احذف آخر صفحة</Button>
                <Button disabled={busy} onClick={() => void run(() => finish(pages))}>إنهاء المستند</Button>
              </div>
            )}
            <Checkbox checked={single} disabled={pages.length > 0} onChange={(e) => setAlone(e.target.checked)}>كل لقطة مستند مستقل</Checkbox>
          </>
        )}
      </div>
    </div>
  );
}

function Capture() {
  const batch = useParam("batch");
  return batch ? <AppShell full><Camera key={batch} batch={batch} /></AppShell> : <ChooseBatch />;
}

export default function Page() {
  return <Suspense><Capture /></Suspense>;
}
