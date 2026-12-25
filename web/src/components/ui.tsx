"use client";

import { LoaderCircle } from "lucide-react";
import { type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type TextareaHTMLAttributes, useEffect,
         useId, useRef } from "react";

const kinds = {
  primary: "bg-brand text-on-brand hover:bg-brand-strong",
  secondary: "border border-control bg-surface text-ink hover:bg-surface-subtle",
  danger: "border border-danger-border bg-surface text-danger hover:bg-danger-bg",
  text: "text-link hover:bg-brand-tint",
};

export function Button({ kind = "primary", busy = false, full = false, className = "", children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { kind?: keyof typeof kinds; busy?: boolean; full?: boolean }) {
  return (
    <button type="button" aria-busy={busy || undefined} {...rest} disabled={rest.disabled || busy}
      className={`inline-flex min-h-control items-center justify-center gap-2 rounded-md px-4 font-semibold
        disabled:cursor-not-allowed disabled:opacity-60 ${full ? "w-full" : ""} ${kinds[kind]} ${className}`}>
      {busy && <LoaderCircle size={20} aria-hidden className="motion-safe:animate-spin" />}
      {children}
    </button>
  );
}

const field = `w-full rounded-md border bg-surface px-3 text-ink aria-invalid:border-danger-border border-control`;

function Labelled({ id, label, error, children }: { id: string; label: string; error?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-small font-medium">{label}</label>
      {children}
      {error && <p id={`${id}-error`} className="text-small text-danger">{error}</p>}
    </div>
  );
}

export function Input({ label, error, ...rest }: InputHTMLAttributes<HTMLInputElement> & { label: string; error?: string }) {
  const id = useId();
  return (
    <Labelled id={id} label={label} error={error}>
      <input id={id} aria-invalid={Boolean(error)} aria-describedby={error ? `${id}-error` : undefined} {...rest}
        className={`${field} min-h-control`} />
    </Labelled>
  );
}

export function Textarea({ label, error, ...rest }:
  TextareaHTMLAttributes<HTMLTextAreaElement> & { label: string; error?: string }) {
  const id = useId();
  return (
    <Labelled id={id} label={label} error={error}>
      <textarea id={id} rows={6} aria-invalid={Boolean(error)} aria-describedby={error ? `${id}-error` : undefined}
        {...rest} className={`${field} resize-y py-2`} />
    </Labelled>
  );
}

const tones = {
  ok: "bg-ok-bg text-ok",
  warn: "bg-warn-bg text-warn",
  danger: "bg-danger-bg text-danger",
  neutral: "bg-neutral-bg text-neutral",
};
export function StatusTag({ tone, children }: { tone: keyof typeof tones; children: ReactNode }) {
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
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog ref={ref} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose(); }}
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

export function PageTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex min-h-control items-center justify-between gap-4">
      <h1 className="text-display font-bold">{children}</h1>
      {action}
    </div>
  );
}
