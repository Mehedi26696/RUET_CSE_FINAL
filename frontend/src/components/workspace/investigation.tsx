"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, BookOpenText, ClipboardList, GitBranch, ListFilter, Network, ScanLine, Snowflake } from "lucide-react";
import { useWorkspace } from "@/components/dashboard";
import { findMapAccount, MoneyMap } from "@/components/money-map";
import { Button } from "@/components/ui/button";
import { api, useAPI, type Case, type CaseDetail, type CaseDetailResponse, type Hop, type Overview, type TimelineEntry } from "@/lib/api";
import { bdt, caseName, clockTime, integer, label, timestamp, usd } from "@/lib/format";
import { caseTimeline, caseWithActivity, portalHops } from "@/lib/portal-records";
import { Details, Dialog, Empty, ErrorBox, Filter, FlowIcon, Loading, Status, Success, ViewLink } from "./ui";

type Selection = { type: "account" | "transfer" | "activity"; id: string } | { type: "case" };
type Tab = "timeline" | "map" | "inspector";
const dateOf = (entry: TimelineEntry) => entry.created_at || entry.city_at || "";
const activityLabel = (entry: TimelineEntry) => entry.action_type
  ? label(entry.action_type)
  : label(entry.operation || entry.kind);

function Timeline({ timeline, selection, onSelect }: {
  timeline: TimelineEntry[]; selection: Selection; onSelect: (id: string) => void;
}) {
  const [filter, setFilter] = useState("");
  const rows = [...timeline].sort((left, right) => Date.parse(dateOf(left)) - Date.parse(dateOf(right))).filter((entry) => {
    if (filter === "actions") return entry.kind.startsWith("ACTION");
    if (filter === "evidence") return ["MESSAGE", "CALLER_UPDATE", "EVIDENCE_SUFFICIENT", "UNSURE"].includes(entry.kind) || ["attachment", "transfer", "transfers", "account"].includes(entry.operation || "");
    return true;
  });
  return <section className="investigation-panel timeline-panel" aria-label="Investigation timeline">
    <header className="invest-panel-head">
      <div><ClipboardList size={17} /><h2>Timeline</h2><span className="count">{timeline.length}</span></div>
      <div className="timeline-filter"><ListFilter size={14} /><Filter value={filter} name="Timeline filter" onChange={setFilter}>
        <option value="">All activities</option><option value="actions">Actions</option><option value="evidence">Evidence</option>
      </Filter></div>
    </header>
    {!rows.length ? <Empty title="No matching activity" kind="clock" /> : <ol className="case-timeline">
      {rows.map((entry) => <li key={entry.id}>
        <button type="button" className={"timeline-entry" + (selection.type === "activity" && selection.id === entry.id ? " selected" : "")}
          onClick={() => onSelect(entry.id)} aria-pressed={selection.type === "activity" && selection.id === entry.id}>
          <FlowIcon kind={entry.kind === "ACTION_REQUEST" ? "outgoing" : entry.kind === "ACTION_RESULT" ? "response" :
            entry.kind === "VALIDATION_BLOCK" ? "failure" : ["MESSAGE", "CALLER_UPDATE"].includes(entry.kind) ? "incoming" : "neutral"} />
          <span className="timeline-copy">
            <span className="timeline-time"><time title={timestamp(dateOf(entry))}>{clockTime(dateOf(entry))}</time><Status value={entry.status} /></span>
            <strong>{activityLabel(entry)}</strong><small>{entry.summary}</small>
          </span>
        </button>
      </li>)}
    </ol>}
  </section>;
}

function PolicyReference({ id }: { id: string }) {
  const { admin, base } = useWorkspace();
  return admin ? <span>{id}</span> : <Link className="view-link" href={base + "/policies?doc=" + encodeURIComponent(id)}><BookOpenText size={14} />{id}</Link>;
}

function EventInspector({ entry }: { entry: TimelineEntry }) {
  const decision = ["DECISION", "UNSURE", "EVIDENCE_SUFFICIENT", "RULE_SELECTION", "VALIDATION_BLOCK"].includes(entry.kind);
  const justification = entry.evidence_sufficient === true ? "The agent recorded enough evidence for the next operation."
    : entry.evidence_gap ? "The agent recorded an evidence gap before proceeding."
      : entry.kind === "RULE_SELECTION" ? "Collected evidence supported selection of a different applicable policy." : null;
  return <>
    <div className="inspector-intro"><h3>{activityLabel(entry)}</h3><p>{entry.summary}</p></div>
    <Details fields={[
      ["Record type", label(entry.kind)], ["Status", <Status value={entry.status} />],
      [entry.created_at ? "Recorded (Dhaka)" : "City time (Dhaka)", timestamp(dateOf(entry))],
      ...(entry.city_at && entry.created_at ? [["City time (Dhaka)", timestamp(entry.city_at)] as [string, string]] : []),
      ...(entry.result_status && entry.kind === "ACTION_RESULT" ? [["Bank result", <Status value={entry.result_status} />] as [string, React.ReactNode]] : []),
      ...(entry.reason ? [["Rejection reason", label(entry.reason)] as [string, string]] : []),
      ...(entry.result ? [["Result", entry.result] as [string, string]] : []),
      ["Policy reference", entry.basis?.length ? entry.basis.join(", ") : entry.policy ? <PolicyReference id={entry.policy} /> : "Unavailable"],
      ...(decision || entry.uncertain ? [["Uncertainty", entry.uncertain || (entry.kind === "UNSURE" ? "Recorded by agent" : "—")], ["Missing information", entry.evidence_gap ? "Evidence gap recorded" : "—"]] as [string, string][] : []),
      ...(entry.correction_influenced ? [["Officer correction", "Influence reported by the model"] as [string, string]] : []),
    ]} />
    {justification && <div className="inspector-section"><h4>Decision basis</h4><p>{justification}</p></div>}
    {!!entry.reasons?.length && <div className="inspector-section"><h4>Reasons</h4>
      <ul className="inspector-list">{[...new Set(entry.reasons)].map((reason) => <li key={reason}>{reason}</li>)}</ul></div>}
    {entry.message_to_caller && <div className="inspector-section"><h4>Reply to caller</h4><p>{entry.message_to_caller}</p></div>}
    <div className="inspector-section"><h4>Supporting evidence</h4>{entry.evidence?.length
      ? <ul className="inspector-list">{[...new Set(entry.evidence)].map((item) => <li key={item}>{item}</li>)}</ul>
      : <p>No visible evidence references for this activity.</p>}</div>
  </>;
}

function TransactionInspector({ hop }: { hop: Hop }) {
  return <>
    <div className="inspector-intro"><h3>Transaction</h3><p className="inspector-amount">{bdt(hop.amount)}</p></div>
    <div className="transfer-route"><div><small>{hop.from_bank}</small><strong>{hop.from_account}</strong></div>
      <ArrowRight size={16} /><div><small>{hop.to_bank}</small><strong>{hop.to_account}</strong></div></div>
    <Details fields={[
      ["Transaction ID", hop.ref || "Private reference"], ["Timestamp (Dhaka)", timestamp(hop.at)],
      ["Evidence", hop.ref ? "Recorded transaction lookup" : "Masked transaction lookup"],
    ]} />
  </>;
}

function Inspector({ data, selection, onSelect, onCorrection }: {
  data: CaseDetail; selection: Selection; onSelect: (selection: Selection) => void; onCorrection: () => void;
}) {
  const { admin, base } = useWorkspace();
  const node = selection.type === "account" ? findMapAccount(selection.id, data.hops, data.accounts, data.freezes) : undefined;
  const hop = selection.type === "transfer" ? data.hops.find((item) => item.id === selection.id) : undefined;
  const entry = selection.type === "activity" ? data.timeline.find((item) => item.id === selection.id) : undefined;
  const transfers = node ? data.hops.filter((item) =>
    (item.from_account === node.account && item.from_bank === node.bank) ||
    (item.to_account === node.account && item.to_bank === node.bank)) : [];
  return <section className="investigation-panel inspector-panel" aria-label="Context inspector">
    <header className="invest-panel-head"><div><ScanLine size={17} /><h2>Inspector</h2></div>
      {selection.type !== "case" && <button className="text-button" onClick={() => onSelect({ type: "case" })}>Case overview</button>}
    </header>
    <div className="inspector-content">
      {node ? <>
        <div className="inspector-intro"><h3>{node.account}</h3><p>{node.cash ? "Cash movement" : node.masked ? "Privacy-masked account" : node.bank + " account"}</p></div>
        <Details fields={[
          ["Bank", node.bank], ["Classification", node.observed?.type ? label(node.observed.type) : "—"],
          ["Observed balance", bdt(node.observed?.balance)], ["Trace inflow", bdt(node.incoming)],
          ["Freeze status", node.freezes.some((freeze) => freeze.status === "ACTIVE") ? <Status value="ACTIVE" /> : node.freezes.length ? <Status value={node.freezes.at(-1)?.status} /> : "No visible freeze"],
        ]} />
        {node.freezes.length > 0 && <div className="inspector-section"><h4>Freeze records</h4><ul className="inspector-list">
          {node.freezes.map((freeze) => <li key={freeze.record_id || freeze.id}><span><strong>{bdt(freeze.amount)} · {label(freeze.kind)}</strong><small>{freeze.id}</small></span><Status value={freeze.status} /></li>)}
        </ul></div>}
        <div className="inspector-section"><h4>Related transactions</h4>
          {transfers.length ? <ul className="inspector-list">{transfers.map((item) => <li key={item.id}>
            <button className="text-button" onClick={() => onSelect({ type: "transfer", id: item.id })}>{item.ref || "Masked transfer"}</button><strong>{bdt(item.amount)}</strong>
          </li>)}</ul> : <p>No transfers recorded for this account.</p>}
        </div>
      </> : hop ? <TransactionInspector hop={hop} /> : entry ? <EventInspector entry={entry} /> : <>
        <div className="inspector-intro"><h3>Case overview</h3><p>Select a graph item or timeline entry to inspect its details.</p></div>
        {data.message && <div className="inspector-section"><h4>Caller report</h4><p>{data.message}</p></div>}
        <Details fields={[
          ["Originating bank", data.bank], ["Opened (Dhaka)", timestamp(data.created_at)],
          ["Current operation", label(data.current_operation)], ["Traced transfers", integer(data.hops.length)],
          ["Evidence", data.needs_evidence ? <Status value="UNCERTAIN" /> : "—"],
        ]} />
        {admin && data.freezes.length > 0 && <div className="inspector-section"><h4>Bank freezes</h4><ul className="inspector-list">
          {data.freezes.map((freeze) => <li key={freeze.record_id || freeze.id}>
            <span><strong>{bdt(freeze.amount)} · {label(freeze.kind)}</strong><small>{freeze.account_id}</small></span><Status value={freeze.status} />
          </li>)}
        </ul></div>}
        <div className="inspector-section"><h4><GitBranch size={15} /> Linked investigations</h4>
          {data.linked_cases.length ? <ul className="inspector-list">{data.linked_cases.map((id) =>
            <li key={id}><ViewLink href={base + "/investigations/" + id}>{id}</ViewLink></li>)}</ul> : <p>No linked investigations recorded.</p>}
        </div>
        {!admin && <div className="inspector-section"><h4>Officer corrections</h4>
          <p>Corrections provide context for future decisions. The agent continues autonomously.</p>
          <Button variant="outline" onClick={onCorrection}>Record a correction</Button>
          {!data.corrections?.length && <p className="correction-note">Prior corrections are unavailable in this view.</p>}
          <ul className="inspector-list corrections">{data.corrections?.map((correction) => <li key={correction.id}>
            <small>{timestamp(correction.created_at)}</small><p>{correction.explanation}</p></li>)}</ul>
        </div>}
      </>}
    </div>
  </section>;
}

function CorrectionDialog({ path, onClose, onSaved }: { path: string; onClose: () => void; onSaved: () => void }) {
  const [value, setValue] = useState("");
  const query = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => api(path + "/corrections", "POST", { explanation: value.trim(), tags: [] }),
    onSuccess: () => { void query.invalidateQueries({ queryKey: [path] }); onSaved(); },
  });
  return <Dialog title="Record a correction" onClose={() => { if (!mutation.isPending) onClose(); }}>
    <form onSubmit={(event) => { event.preventDefault(); mutation.mutate(); }} className="editor">
      <p className="muted">Describe the evidence or policy interpretation the agent should reconsider.</p>
      <label>Explanation<textarea value={value} onChange={(event) => setValue(event.target.value)} minLength={8} maxLength={4000} required rows={5} /></label>
      <ErrorBox error={mutation.error} />
      <div className="dialog-actions"><Button type="button" variant="outline" disabled={mutation.isPending} onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={mutation.isPending || value.trim().length < 8}>{mutation.isPending ? "Recording…" : "Record correction"}</Button></div>
    </form>
  </Dialog>;
}

export function Investigation({ id }: { id: string }) {
  const { admin, base, user } = useWorkspace();
  const path = (admin ? "admin" : "portal") + "/cases/" + encodeURIComponent(id);
  const detail = useAPI<CaseDetailResponse>(path);
  const index = useAPI<Case[]>("portal/cases", !admin);
  const overview = useAPI<Overview>("admin/overview", admin);
  const [selection, setSelection] = useState<Selection>({ type: "case" });
  const [tab, setTab] = useState<Tab>("map");
  const [correctionOpen, setCorrectionOpen] = useState(false);
  const [saved, setSaved] = useState(false);
  const raw = detail.data;
  const indexed = (admin ? overview.data?.cases : index.data)?.find((row) => row.id === id);
  const adminUsage = overview.data?.costs.filter((row) => row.case_uuid === id);
  const adminCost = adminUsage?.length ? adminUsage.reduce((sum, row) => sum + (row.cost_usd || 0), 0) : undefined;
  const opening: TimelineEntry[] = indexed?.created_at ? [{
    id: "opening-" + id, kind: "MESSAGE", summary: "Incoming message opened this case",
    created_at: indexed.created_at, status: "RECEIVED",
  }] : [];
  const accounts = raw?.accounts.filter((account) => admin || account.bank === user.bank) || [];
  const bankByAccount = new Map(accounts.map((account) => [account.account_id, account.bank]));
  if (admin) {
    for (const hop of raw?.hops || []) {
      bankByAccount.set(hop.from_account, hop.from_bank);
      bankByAccount.set(hop.to_account, hop.to_bank);
    }
  }
  const data: CaseDetail | undefined = raw && {
    ...caseWithActivity(indexed || { id, city_case_id: null, bank: "—", created_at: "", status: raw.status }, raw),
    city_case_id: raw.city_case_id ?? indexed?.city_case_id ?? null,
    status: raw.status, message: raw.message, progress: raw.progress,
    timeline: [...opening, ...caseTimeline(raw)], hops: admin ? raw.hops : portalHops(raw.hops),
    accounts,
    freezes: raw.freezes.map((freeze) => ({
      ...freeze, bank: admin ? bankByAccount.get(freeze.account_id) : user.bank || undefined,
      record_id: id + ":" + freeze.id, case_uuid: id,
    })),
    corrections: [], linked_cases: raw.linked_cases,
  };
  function select(value: Selection) {
    setSelection(value);
    setTab("inspector");
  }
  return <div className="investigation">
    <header className="case-header">
      <div className="case-heading"><Link href={base + "/investigations"} className="icon-button back-button" title="All investigations" aria-label="Back to investigations"><ArrowLeft size={17} /></Link>
        <div><p>Investigation</p><h1 title={data ? caseName(data) : id}>{data ? caseName(data) : id}</h1></div><Status value={data?.progress?.guarding_freeze ? "MONEY_HELD" : data?.status} />
      </div>
      {data && <div className="case-header-fields">
        <div><small>Origin bank</small><strong>{data.bank}</strong></div>
        <div><small><Snowflake size={13} />{admin ? "Active frozen" : "Bank funds frozen"}</small><strong>{bdt(data.freezes.filter((freeze) => freeze.status === "ACTIVE").reduce((sum, freeze) => sum + freeze.amount, 0))}</strong></div>
        <div><small>Model estimate</small><strong>{usd(admin ? adminCost : data.estimated_cost_usd)}{data.cost_incomplete && <span title="At least one call was unpriced" className="warn-text"> · Partial</span>}</strong></div>
      </div>}
    </header>
    <ErrorBox error={detail.error} retry={() => void detail.refetch()} />
    {saved && <Success>Correction recorded.</Success>}
    {detail.isPending && <Loading>Loading investigation…</Loading>}
    {data && <>
      <nav aria-label="Investigation panels" className="case-tab-bar">
        {([["timeline", "Timeline"], ["map", "Money map"], ["inspector", "Inspector"]] as const).map(([value, title]) =>
          <button key={value} onClick={() => setTab(value)} aria-pressed={tab === value}>{title}</button>)}
      </nav>
      <div className={"investigation-grid tab-" + tab}>
        <Timeline timeline={data.timeline} selection={selection} onSelect={(activity) => select({ type: "activity", id: activity })} />
        <section className="investigation-panel map-panel" aria-label="Money map">
          <header className="invest-panel-head"><div><Network size={17} /><h2>Money map</h2></div><span className="muted">{data.hops.length} {data.hops.length === 1 ? "transfer" : "transfers"}</span></header>
          {data.progress && data.progress.stolen > 0 && <p className="case-progress">{bdt(data.progress.held)} held of {bdt(data.progress.stolen)} reported stolen</p>}
          <MoneyMap hops={data.hops} accounts={data.accounts} freezes={data.freezes}
            selected={selection.type !== "case" ? selection.id : undefined}
            onAccount={(account) => select({ type: "account", id: account })}
            onTransfer={(hop) => select({ type: "transfer", id: hop.id })} />
        </section>
        <Inspector data={data} selection={selection} onSelect={select} onCorrection={() => { setSaved(false); setCorrectionOpen(true); }} />
      </div>
    </>}
    {correctionOpen && <CorrectionDialog path={path} onClose={() => setCorrectionOpen(false)} onSaved={() => { setCorrectionOpen(false); setSaved(true); }} />}
  </div>;
}
