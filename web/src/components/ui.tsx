"use client";

import { ArrowRight, Camera, LoaderCircle, Paperclip } from "lucide-react";
import Link from "next/link";
import { type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes,
         type TextareaHTMLAttributes, useEffect, useId, useRef } from "react";
import { DIALOG_SHOWN, getLock } from "@/lib/lock";

const kinds = {
  primary: "bg-brand text-on-brand hover:bg-brand-strong",
  secondary: "border border-control bg-surface text-ink hover:bg-surface-subtle",
  danger: "border border-danger-border bg-surface text-danger hover:bg-danger-bg",
  text: "text-link hover:bg-brand-tint",
};

const shape = `inline-flex min-h-control items-center justify-center gap-2 rounded-md px-4 text-center font-semibold`;

/** Looks like a button and goes to another screen. */
export function ButtonLink({ kind = "primary", href, className = "", children }:
  { kind?: keyof typeof kinds; href: string; className?: string; children: ReactNode }) {
  return <Link href={href} className={`${shape} ${kinds[kind]} ${className}`}>{children}</Link>;
}

export function Button({ kind = "primary", busy = false, full = false, className = "", children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { kind?: keyof typeof kinds; busy?: boolean; full?: boolean }) {
  return (
    <button type="button" aria-busy={busy || undefined} {...rest} disabled={rest.disabled || busy}
      className={`${shape} disabled:cursor-not-allowed disabled:opacity-60 ${full ? "w-full" : ""} ${kinds[kind]} ${className}`}>
      {busy && <LoaderCircle size={20} aria-hidden className="motion-safe:animate-spin" />}
      {children}
    </button>
  );
}

const field = `w-full rounded-md border bg-surface px-3 text-ink aria-invalid:border-danger-border border-control`;

function Labelled({ id, label, hint, error, children }:
  { id: string; label: string; hint?: ReactNode; error?: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-small font-medium">{label}</label>
      {children}
      {hint && <p id={`${id}-hint`} className="text-small text-ink-muted">{hint}</p>}
      {error && <p id={`${id}-error`} className="text-small text-danger">{error}</p>}
    </div>
  );
}

interface Naming { label: string; hint?: ReactNode; error?: string }
const told = (id: string, { hint, error }: Naming) =>
  [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ") || undefined;

export function Input({ label, hint, error, ...rest }: InputHTMLAttributes<HTMLInputElement> & Naming) {
  const id = useId();
  return (
    <Labelled id={id} label={label} hint={hint} error={error}>
      <input id={id} aria-invalid={Boolean(error)} aria-describedby={told(id, { label, hint, error })} {...rest}
        className={`${field} min-h-control`} />
    </Labelled>
  );
}

export function Select({ label, hint, error, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & Naming) {
  const id = useId();
  return (
    <Labelled id={id} label={label} hint={hint} error={error}>
      <select id={id} aria-invalid={Boolean(error)} aria-describedby={told(id, { label, hint, error })} {...rest}
        className={`${field} min-h-control`}>{children}</select>
    </Labelled>
  );
}

export function Checkbox({ children, ...rest }: InputHTMLAttributes<HTMLInputElement> & { children: ReactNode }) {
  return (
    <label className="flex min-h-touch items-center gap-3">
      <input type="checkbox" {...rest} className="size-5 shrink-0 accent-brand" />
      <span>{children}</span>
    </label>
  );
}

/** A real file field that looks like a button. `camera` opens the camera on a phone. */
export function FileButton({ children, accept, camera, multiple, disabled, kind = "secondary", onFiles }:
  { children: ReactNode; accept: string; camera?: boolean; multiple?: boolean; disabled?: boolean;
    kind?: keyof typeof kinds; onFiles: (files: File[]) => void }) {
  const Icon = camera ? Camera : Paperclip;
  return (
    <label className={`${shape} ${kinds[kind]} relative cursor-pointer focus-within:ring-2 focus-within:ring-brand
      has-disabled:cursor-not-allowed has-disabled:opacity-60`}>
      <Icon size={20} aria-hidden />{children}
      <input type="file" className="sr-only" accept={accept} multiple={multiple} disabled={disabled}
        capture={camera ? "environment" : undefined}
        onChange={(e) => {
          const files = [...(e.target.files ?? [])];
          e.target.value = ""; // so that choosing the same file again is noticed
          if (files.length) onFiles(files);
        }} />
    </label>
  );
}

export function Textarea({ label, hint, error, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement> & Naming) {
  const id = useId();
  return (
    <Labelled id={id} label={label} hint={hint} error={error}>
      <textarea id={id} rows={6} aria-invalid={Boolean(error)} aria-describedby={told(id, { label, hint, error })}
        {...rest} className={`${field} resize-y py-2`} />
    </Labelled>
  );
}

export type Tone = "ok" | "warn" | "danger" | "neutral";
const tones: Record<Tone, string> = {
  ok: "bg-ok-bg text-ok",
  warn: "bg-warn-bg text-warn",
  danger: "bg-danger-bg text-danger",
  neutral: "bg-neutral-bg text-neutral",
};
export function StatusTag({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`inline-block shrink-0 whitespace-nowrap rounded-sm px-2 text-caption font-medium ${tones[tone]}`}>
      {children}
    </span>
  );
}

export function Banner({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 rounded-lg bg-brand-tint p-4 md:flex-row md:items-center md:justify-between">
      <p>{children}</p>
      {action}
    </div>
  );
}

export function EmptyState({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-4 rounded-lg border border-line bg-surface px-4 py-10 text-center">
      <p className="text-ink-muted">{children}</p>
      {action}
    </div>
  );
}

export function Skeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div role="status" aria-label="جارٍ التحميل" className="flex flex-col gap-3">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-4">
          <div className="h-4 w-3/4 rounded-sm bg-neutral-bg" />
          <div className="h-4 w-1/3 rounded-sm bg-neutral-bg" />
        </div>
      ))}
    </div>
  );
}

/** A sheet from the bottom on a phone, a centred dialog from 1024. The browser keeps focus inside it. */
export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  // Also when the browser closes it by itself: Chrome does on a second Escape or Back, whatever onCancel answers.
  const show = () => {
    if (!ref.current || ref.current.open) return;
    ref.current.showModal();
    dispatchEvent(new Event(DIALOG_SHOWN));
  };
  useEffect(() => {
    const dialog = ref.current;
    show();
    return () => dialog?.close();
  }, []);
  return (
    <dialog ref={ref} aria-labelledby={id} onClose={show}
      onCancel={(e) => { e.preventDefault(); if (!getLock().locked) onClose(); }}
      className="mx-auto mb-0 mt-auto w-full max-w-full rounded-t-lg bg-surface text-ink lg:m-auto lg:w-1/2 lg:max-w-content
        lg:rounded-lg">
      <div className="safe-bottom">
        <div className="flex flex-col gap-4 p-4 lg:p-6">
          <h2 id={id} className="text-title font-bold">{title}</h2>
          {children}
        </div>
      </div>
    </dialog>
  );
}

export function PageTitle({ children, action, back }: { children: ReactNode; action?: ReactNode; back?: string }) {
  return (
    <div className="flex flex-col gap-1">
      {back && (
        <Link href={back} className="inline-flex min-h-touch items-center gap-2 self-start font-medium text-link">
          <ArrowRight size={20} aria-hidden />رجوع
        </Link>
      )}
      <div className="flex min-h-control flex-wrap items-center justify-between gap-3">
        <h1 className="min-w-0 break-words text-display font-bold">{children}</h1>
        {action}
      </div>
    </div>
  );
}

export function Card({ title, action, children }: { title?: ReactNode; action?: ReactNode; children?: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-3 rounded-lg border border-line bg-surface p-4">
      {(title || action) && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          {title && <h2 className="text-heading font-bold">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

/** One line that says what went wrong and what to do. */
export const Problem = ({ children }: { children?: ReactNode }) =>
  children ? <p role="alert" className="text-danger">{children}</p> : null;

/** What is still possible without a network (DESIGN_SYSTEM 9). */
export const OfflineNotice = ({ children }: { children: ReactNode }) =>
  <p role="status" className="rounded-lg bg-neutral-bg p-3 text-neutral">{children}</p>;

/** Names and values, side by side. */
export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-x-6 gap-y-2 md:grid-cols-2">
      {rows.filter(([, value]) => value !== "" && value !== null && value !== undefined).map(([name, value]) => (
        <div key={name} className="flex min-w-0 items-baseline justify-between gap-3 border-b border-line py-1">
          <dt className="shrink-0 text-small text-ink-muted">{name}</dt>
          <dd className="min-w-0 break-words text-end">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Choices with a count on each. They scroll inside their own strip on a phone. */
export function FilterChips<T extends string>({ label, value, options, onChange }:
  { label: string; value: T; options: { value: T; label: string; count?: number }[]; onChange: (value: T) => void }) {
  return (
    <div role="group" aria-label={label} className="-mx-1 flex gap-2 overflow-x-auto p-1">
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)}
          className={`min-h-touch shrink-0 whitespace-nowrap rounded-pill border px-4 font-medium
            ${o.value === value ? "border-brand bg-brand text-on-brand" : "border-control bg-surface"}`}>
          {o.label}{o.count !== undefined && ` (${o.count.toLocaleString("en-US")})`}
        </button>
      ))}
    </div>
  );
}

/** One rule for every table: a real one from 1024, cards below it (DESIGN_SYSTEM 5.3). */
export function DataTable<T>({ label, heads, rows, id, cells, card, href }: {
  label: string; heads: string[]; rows: T[]; id: (row: T) => string; cells: (row: T) => ReactNode[];
  card: (row: T) => ReactNode; href?: (row: T) => string }) {
  return (
    <>
      <ul aria-label={label} className="flex flex-col gap-3 lg:hidden">
        {rows.map((row) => (
          <li key={id(row)} className="rounded-lg border border-line bg-surface">
            {href ? <Link href={href(row)} className="flex min-h-touch flex-col gap-1 rounded-lg p-4">{card(row)}</Link>
              : <div className="flex flex-col gap-1 p-4">{card(row)}</div>}
          </li>
        ))}
      </ul>
      <div className="hidden rounded-lg border border-line bg-surface lg:block">
        <table aria-label={label} className="w-full">
          <thead>
            <tr>{heads.map((h) => (
              <th key={h} scope="col" className="p-3 text-start text-small font-medium text-ink-muted">{h}</th>))}</tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={id(row)} className="relative border-t border-line hover:bg-surface-subtle">
                {cells(row).map((cell, i) => (
                  <td key={heads[i]} className="p-3 align-middle">
                    {i === 0 && href ? <Link href={href(row)} className="inline-flex min-h-control items-center font-medium
                      text-link after:absolute after:inset-0">{cell}</Link> : cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

export const More = ({ next, busy, onMore }: { next?: string | null; busy: boolean; onMore: () => void }) =>
  next ? <Button kind="secondary" busy={busy} onClick={onMore}>المزيد من الصفوف</Button> : null;

/** A question before something that cannot be taken back. */
export function Confirm({ title, children, action, danger, busy, error, onYes, onClose }: {
  title: string; children: ReactNode; action: string; danger?: boolean; busy?: boolean; error?: string;
  onYes: () => void; onClose: () => void }) {
  return (
    <Dialog title={title} onClose={onClose}>
      {children}
      <Problem>{error}</Problem>
      <div className="flex flex-col gap-2 lg:flex-row">
        <Button kind={danger ? "danger" : "primary"} busy={busy} onClick={onYes}>{action}</Button>
        <Button kind="secondary" onClick={onClose}>رجوع</Button>
      </div>
    </Dialog>
  );
}
