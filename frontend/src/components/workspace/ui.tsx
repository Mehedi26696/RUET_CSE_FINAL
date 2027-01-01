"use client";

import { useEffect, useRef, type ReactNode } from "react";
import Link from "next/link";
import { AlertCircle, ArrowDown, ArrowDownRight, ArrowUpRight, Check, ChevronRight, CircleDashed, Clock3, FileSearch, Hourglass, Inbox, LoaderCircle, Search, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { label } from "@/lib/format";

export function Brand({ compact = false }: { compact?: boolean }) {
  return <span className="brand">
    <span className="brand-symbol"><Hourglass size={20} strokeWidth={1.8} aria-hidden /></span>
    {!compact && <span>GoldenHour</span>}
  </span>;
}

export function PageHeader({ title, description, children }: { title: string; description?: string; children?: ReactNode }) {
  return <header className="page-heading">
    <div><h1>{title}</h1>{description && <p>{description}</p>}</div>
    {children && <div className="page-actions">{children}</div>}
  </header>;
}

export function SectionTitle({ title, children }: { title: string; children?: ReactNode }) {
  return <header className="section-title"><h2>{title}</h2>{children}</header>;
}

export function Status({ value }: { value?: string | null }) {
  if (!value) return <span className="muted">—</span>;
  const tone = ["ACTIVE", "APPROVED", "CONNECTED", "RUNNING", "RECOVERED", "ACCEPTED", "VERIFIED", "VALID"].includes(value)
    ? "good" : ["FAILED", "REJECTED", "REFUSED", "SUSPENDED", "LOST", "INVALID"].includes(value)
      ? "bad" : ["PENDING", "STARTED", "RETRY", "UNCERTAIN", "BLOCKED", "UNDER_REVIEW", "JOINING", "PARTIAL"].includes(value)
        ? "warn" : "neutral";
  return <span className={"status " + tone}><i />{label(value)}</span>;
}

export function Empty({ title, description, kind = "inbox" }: { title: string; description?: string; kind?: "inbox" | "search" | "clock" }) {
  const Icon = kind === "clock" ? Clock3 : kind === "search" ? FileSearch : Inbox;
  return <div className="empty"><span className="empty-icon"><Icon size={20} strokeWidth={1.5} /></span>
    <strong>{title}</strong>{description && <p>{description}</p>}
  </div>;
}

export function ErrorBox({ error, retry }: { error?: Error | null; retry?: () => void }) {
  return error ? <div className="feedback error" role="alert"><AlertCircle size={16} />
    <span>{error.message}</span>{retry && <button className="text-button" onClick={retry}>Retry</button>}
  </div> : null;
}

export function Success({ children }: { children: ReactNode }) {
  return <div className="feedback success" role="status"><Check size={16} />{children}</div>;
}

export function Loading({ children = "Loading…" }: { children?: ReactNode }) {
  return <div className="loading" role="status"><LoaderCircle size={17} className="spin" />{children}</div>;
}

export function SearchField({ value, onChange, placeholder = "Search", name, autoFocus = false }: {
  value: string; onChange: (value: string) => void; placeholder?: string; name?: string; autoFocus?: boolean;
}) {
  return <label className="search-field"><Search size={16} />
    <input type="search" autoFocus={autoFocus} aria-label={name || placeholder} value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} />
  </label>;
}

export function Filter({ value, onChange, name, children }: {
  value: string; onChange: (value: string) => void; name: string; children: ReactNode;
}) {
  return <select className="filter" aria-label={name} value={value} onChange={(event) => onChange(event.target.value)}>{children}</select>;
}

export function Details({ fields }: { fields: [string, ReactNode][] }) {
  return <dl className="details">{fields.map(([term, value]) => <div key={term}><dt>{term}</dt><dd>{value ?? "—"}</dd></div>)}</dl>;
}

export function ViewLink({ href, children }: { href: string; children: ReactNode }) {
  return <Link className="view-link" href={href}>{children}<ChevronRight size={14} /></Link>;
}

export function Dialog({ title, onClose, children, className = "" }: {
  title: string; onClose: () => void; children: ReactNode; className?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return <dialog ref={ref} className={"dialog " + className} aria-label={title}
    onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <header className="section-title"><h2>{title}</h2><button type="button" className="icon-button" aria-label="Close dialog" onClick={onClose}><X size={18} /></button></header>
    <div className="dialog-body">{children}</div>
  </dialog>;
}

export function Confirm({ title, description, action, busy, onClose, onConfirm, error }: {
  title: string; description: string; action: string; busy: boolean; onClose: () => void;
  onConfirm: () => void; error?: Error | null;
}) {
  return <Dialog title={title} onClose={() => { if (!busy) onClose(); }}>
    <p className="muted">{description}</p>
    <ErrorBox error={error} />
    <div className="dialog-actions"><Button variant="outline" disabled={busy} onClick={onClose}>Cancel</Button>
      <Button variant="destructive" disabled={busy} onClick={onConfirm}>{busy ? "Working…" : action}</Button></div>
  </Dialog>;
}

export function FlowIcon({ kind }: { kind: "incoming" | "outgoing" | "failure" | "response" | "neutral" }) {
  const Icon = { incoming: ArrowDownRight, outgoing: ArrowUpRight, failure: AlertCircle, response: ArrowDown, neutral: CircleDashed }[kind];
  return <span className={"flow-icon " + kind}><Icon size={16} strokeWidth={1.75} /></span>;
}
