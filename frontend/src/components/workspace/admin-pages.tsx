"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Building2, CircleAlert } from "lucide-react";
import { useWorkspace } from "@/components/dashboard";
import { Button } from "@/components/ui/button";
import { api, useAPI, type Failure, type Overview, type RunDetail, type Usage, type User } from "@/lib/api";
import { BANKS, bdt, caseName, exchangeNote, integer, label, sameText, timestamp, usd } from "@/lib/format";
import { Confirm, Details, Dialog, Empty, ErrorBox, Filter, Loading, PageHeader, SearchField, SectionTitle, Status, Success } from "./ui";

export function BankManagement() {
  const officers = useAPI<User[]>("admin/banks");
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [target, setTarget] = useState<User | null>(null);
  const [feedback, setFeedback] = useState("");
  const query = useQueryClient();
  const mutation = useMutation({
    mutationFn: ({ user, next }: { user: User; next: "APPROVED" | "SUSPENDED" }) => api("admin/banks/" + user.id, "PATCH", { status: next }),
    onSuccess: (_, { user, next }) => {
      query.setQueryData<User[]>(["admin/banks"], (rows) => rows?.map((row) => row.id === user.id ? { ...row, status: next } : row));
      void query.invalidateQueries({ queryKey: ["admin/banks"] });
      setFeedback(next === "SUSPENDED" ? "Portal access suspended." : user.status === "PENDING" ? "Portal access approved." : "Portal access reactivated.");
      setTarget(null);
    },
  });
  const rows = officers.data?.filter((user) => (!status || user.status === status) && sameText(search, user.email, user.bank, user.status)) || [];
  return <div className="page">
    <PageHeader title="Bank Management" description="Manage officer registrations and portal access across the five banks." />
    <div className="bank-directory" aria-label="Portal access by bank">
      {BANKS.map((bank) => <button key={bank.id} className={search === bank.id ? "active" : ""} onClick={() => setSearch(search === bank.id ? "" : bank.id)}>
        <Building2 size={17} /><span><strong>{bank.id}</strong><small>{officers.data ? integer(officers.data.filter((user) => user.bank === bank.id).length) + " officers" : "—"}</small></span>
      </button>)}
    </div>
    <ErrorBox error={officers.error || (!target ? mutation.error : null)} retry={officers.error ? () => void officers.refetch() : undefined} />
    {feedback && <Success>{feedback}</Success>}
    <section className="surface">
      <div className="toolbar"><SearchField value={search} onChange={setSearch} placeholder="Search officer email or bank" />
        <Filter name="Portal access status" value={status} onChange={setStatus}>
          <option value="">All statuses</option><option value="PENDING">Pending</option><option value="APPROVED">Approved</option><option value="SUSPENDED">Suspended</option>
        </Filter>
      </div>
      {officers.isPending ? <Loading /> : !rows.length && officers.data ? <Empty title="No officers match these filters" /> : rows.length > 0 && <div className="table-wrap"><table>
        <thead><tr><th>Officer email</th><th>Bank</th><th>Portal access</th><th>Registered (Dhaka)</th><th><span className="sr-only">Access action</span></th></tr></thead>
        <tbody>{rows.map((user) => <tr key={user.id}>
          <td><strong>{user.email}</strong></td><td>{user.bank}</td><td><Status value={user.status} /></td><td>{timestamp(user.created_at)}</td>
          <td className="row-end"><Button variant="outline" disabled={mutation.isPending} onClick={() => {
            setFeedback(""); mutation.reset();
            if (user.status === "APPROVED") setTarget(user);
            else mutation.mutate({ user, next: "APPROVED" });
          }}>{user.status === "APPROVED" ? "Suspend" : user.status === "PENDING" ? "Approve" : "Reactivate"}</Button></td>
        </tr>)}</tbody>
      </table></div>}
    </section>
    {target && <Confirm title="Suspend portal access" description={"Suspend access for " + target.email + "? Autonomous investigations will continue."}
      action="Suspend access" onClose={() => setTarget(null)} busy={mutation.isPending} error={mutation.error}
      onConfirm={() => mutation.mutate({ user: target, next: "SUSPENDED" })} />}
  </div>;
}

export function Failures() {
  const failures = useAPI<Failure[]>("admin/errors");
  const overview = useAPI<Overview>("admin/overview");
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const [run, setRun] = useState("");
  const [selected, setSelected] = useState<Failure | null>(null);
  const runs = new Map(overview.data?.runs.map((item) => [item.id, item.city_run_id]));
  const rows = failures.data?.filter((failure) => (
    (!kind || (kind === "rejection" ? failure.category === "BANK_REJECTION" : failure.category !== "BANK_REJECTION")) &&
    (!run || (run === "none" ? !failure.run_uuid : run === failure.run_uuid)) &&
    sameText(search, failure.message, failure.category, failure.run_uuid, failure.run_uuid ? runs.get(failure.run_uuid) : undefined)
  )) || [];
  return <div className="page">
    <PageHeader title="Failures" description="Inspect operational errors and policy-based bank rejections." />
    <ErrorBox error={failures.error || overview.error} retry={() => { void failures.refetch(); void overview.refetch(); }} />
    <div className="diagnostic-strip">
      <div><CircleAlert size={17} /><span>Operational errors</span><strong>{integer(failures.data?.filter((failure) => failure.category !== "BANK_REJECTION").length)}</strong></div>
      <div><Building2 size={17} /><span>Bank rejections</span><strong>{integer(failures.data?.filter((failure) => failure.category === "BANK_REJECTION").length)}</strong></div>
      <small>Latest 200 recorded exceptions</small>
    </div>
    <section className="surface">
      <div className="toolbar"><SearchField value={search} onChange={setSearch} placeholder="Search error, reason or run" />
        <Filter value={kind} onChange={setKind} name="Exception type"><option value="">All types</option><option value="error">Operational errors</option><option value="rejection">Bank rejections</option></Filter>
        <Filter value={run} onChange={setRun} name="Exception run"><option value="">All runs</option><option value="none">No run assigned</option>
          {[...new Set(failures.data?.map((item) => item.run_uuid).filter(Boolean) as string[] | undefined)].map((id) => <option key={id} value={id}>{runs.get(id) || id}</option>)}</Filter>
      </div>
      {failures.isPending ? <Loading /> : !rows.length && failures.data ? <Empty title="No matching exceptions" /> : rows.length > 0 && <div className="table-wrap"><table>
        <thead><tr><th>Recorded (Dhaka)</th><th>Type</th><th>Category and detail</th><th>Simulation run</th><th><span className="sr-only">Inspect</span></th></tr></thead>
        <tbody>{rows.map((failure) => <tr key={failure.id}>
          <td>{timestamp(failure.created_at)}</td><td><Status value={failure.category === "BANK_REJECTION" ? "REJECTED" : "FAILED"} /></td>
          <td><strong>{label(failure.category)}</strong><small className="truncate-cell" title={failure.message}>{failure.message}</small></td>
          <td>{failure.run_uuid ? runs.get(failure.run_uuid) || failure.run_uuid : "—"}</td>
          <td className="row-end"><button className="icon-button" onClick={() => setSelected(failure)} aria-label={"Inspect " + label(failure.category)}><ArrowUpRight size={17} /></button></td>
        </tr>)}</tbody>
      </table></div>}
    </section>
    {selected && <Dialog title={label(selected.category)} onClose={() => setSelected(null)}>
      <Details fields={[["Type", selected.category === "BANK_REJECTION" ? "Bank rejection" : "Operational error"],
        ["Recorded (Dhaka)", timestamp(selected.created_at)], ["Run ID", selected.run_uuid], ["Record ID", selected.id]]} />
      <div className="inspector-section"><h4>Recorded detail</h4><p>{selected.message}</p></div>
    </Dialog>}
  </div>;
}

function UsageTable({ rows, names, coverageKnown }: { rows: Usage[]; names?: Map<string, string>; coverageKnown: boolean }) {
  const [ascending, setAscending] = useState(false);
  const sorted = [...rows].sort((left, right) => {
    if (left.cost_usd === null) return right.cost_usd === null ? left.model.localeCompare(right.model) : 1;
    if (right.cost_usd === null) return -1;
    return (left.cost_usd - right.cost_usd) * (ascending ? 1 : -1);
  });
  return <div className="table-wrap"><table>
    <thead><tr>{names && <th>Investigation</th>}<th>Model</th><th className="num">Input tokens</th><th className="num">Output tokens</th>
      <th className="num" aria-sort={ascending ? "ascending" : "descending"}><button className="sort-button" onClick={() => setAscending(!ascending)}>Est. USD {ascending ? "↑" : "↓"}</button></th><th className="num">Indicative BDT</th><th className="num">Unpriced calls</th></tr></thead>
    <tbody>{sorted.map((row) => <tr key={(row.case_uuid || "") + row.model}>
      {names && <td>{row.case_uuid ? <Link className="table-link" href={"/admin/investigations/" + row.case_uuid}>{names.get(row.case_uuid) || row.case_uuid}</Link> : "—"}</td>}
      <td><strong>{row.model}</strong></td><td className="num">{integer(row.input_tokens)}</td><td className="num">{integer(row.output_tokens)}</td>
      <td className="num">{row.cost_usd == null ? "Unpriced" : !coverageKnown && row.cost_usd === 0 ? "—" : usd(row.cost_usd)}
        {row.cost_usd != null && !!row.unpriced_calls && <small>Partial estimate</small>}</td>
      <td className="num">{!coverageKnown && row.cost_bdt === 0 ? "—" : bdt(row.cost_bdt)}</td><td className="num">{integer(row.unpriced_calls ?? (coverageKnown ? 0 : undefined))}</td>
    </tr>)}</tbody>
  </table></div>;
}

export function ModelUsage() {
  const overview = useAPI<Overview>("admin/overview");
  const [runId, setRunId] = useState("");
  const [search, setSearch] = useState("");
  const run = useAPI<RunDetail>("debug/runs/" + (runId || "none"), !!runId);
  const data = runId ? run.data : overview.data;
  const source = runId ? run.data?.spend : overview.data?.costs;
  const names = new Map(overview.data?.cases.map((row) => [row.id, caseName(row)]));
  const filtered = source?.filter((row) => sameText(search, row.model, row.case_uuid, row.case_uuid ? names.get(row.case_uuid) : undefined));
  const unpriced = runId ? undefined : overview.data?.unpriced_calls;
  const coverageKnown = overview.data?.unpriced_calls === 0;
  const priced = source?.filter((item) => item.cost_usd != null) || [];
  const total = priced.length ? priced.reduce((sum, item) => sum + (item.cost_usd || 0), 0) : null;
  return <div className="page">
    <PageHeader title="Model Usage" description="Recorded token usage and estimated expenditure." />
    <ErrorBox error={overview.error || run.error} retry={() => { void overview.refetch(); if (runId) void run.refetch(); }} />
    <section className="usage-summary" aria-label="Model expenditure summary">
      <div><span>Estimated spend</span><strong>{usd(total)}</strong><small>{unpriced ? integer(unpriced) + " unpriced calls excluded" : coverageKnown ? "USD" : "Pricing coverage unavailable"}</small></div>
      <div><span>Recorded input tokens</span><strong>{integer(source?.reduce((sum, item) => sum + item.input_tokens, 0))}</strong></div>
      <div><span>Recorded output tokens</span><strong>{integer(source?.reduce((sum, item) => sum + item.output_tokens, 0))}</strong></div>
    </section>
    <section className="surface">
      <SectionTitle title={runId ? "Run-level usage by model" : "Case-level usage by model"}>{data && <small className="muted">{exchangeNote(data)}</small>}</SectionTitle>
      <div className="toolbar">
        <SearchField value={search} onChange={setSearch} placeholder={runId ? "Search model" : "Search model or case"} />
        <Filter value={runId} onChange={setRunId} name="Model usage run"><option value="">All runs · case view</option>
          {overview.data?.runs.map((item) => <option key={item.id} value={item.id}>{item.city_run_id}</option>)}</Filter>
      </div>
      {!coverageKnown && !!source?.length && <p className="coverage-note">Unpriced calls are counted across all runs. The service does not attribute them to individual rows.</p>}
      {(runId ? run.isPending : overview.isPending) ? <Loading /> : filtered?.length ? <UsageTable rows={filtered} names={!runId ? names : undefined} coverageKnown={coverageKnown} />
        : source && <Empty title={source.length ? "No matching model usage" : "No model usage recorded"} />}
    </section>
  </div>;
}
