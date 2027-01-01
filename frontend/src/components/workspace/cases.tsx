"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowDown, ArrowUp, ArrowUpRight, ChevronRight } from "lucide-react";
import { useWorkspace } from "@/components/dashboard";
import { useAPI, type Case, type Overview } from "@/lib/api";
import { BANKS, caseName, label, sameText, timestamp, usd } from "@/lib/format";
import { caseWithActivity, useBankRecords } from "@/lib/portal-records";
import { Empty, ErrorBox, Filter, Loading, PageHeader, SearchField, Status } from "./ui";

export function CaseTable({ rows, compact = false, empty = "No investigations recorded" }: { rows: Case[]; compact?: boolean; empty?: string }) {
  const { base } = useWorkspace();
  const [sort, setSort] = useState<{ field: "created_at" | "bank" | "status"; asc: boolean }>({ field: "created_at", asc: false });
  const sorted = [...rows].sort((left, right) => (left[sort.field] || "").localeCompare(right[sort.field] || "") * (sort.asc ? 1 : -1));
  function heading(title: string, field: typeof sort.field) {
    const Icon = sort.asc ? ArrowUp : ArrowDown;
    return <th scope="col" aria-sort={sort.field === field ? (sort.asc ? "ascending" : "descending") : undefined}>
      <button className="sort-button" onClick={() => setSort({ field, asc: sort.field === field ? !sort.asc : true })}>{title}{sort.field === field && <Icon size={13} />}</button>
    </th>;
  }
  if (!rows.length) return <Empty title={empty} />;
  return <div className="table-wrap"><table>
    <thead><tr><th scope="col">Case ID</th>{heading("Origin bank", "bank")}{heading("Status", "status")}
      <th scope="col">Latest operation</th>{!compact && <>{heading("Opened (Dhaka)", "created_at")}<th scope="col" className="num">Model estimate</th></>}<th scope="col"><span className="sr-only">Open case</span></th>
    </tr></thead>
    <tbody>{sorted.map((row) => <tr key={row.id}>
      <td><Link className="table-link" title={caseName(row)} href={base + "/investigations/" + row.id}>{caseName(row)}</Link>
        {row.needs_evidence && <small className="warn-text">Evidence required</small>}</td>
      <td>{row.bank}</td><td><Status value={row.status} /></td><td>{label(row.current_operation)}</td>
      {!compact && <><td>{timestamp(row.created_at)}</td><td className="num">{usd(row.estimated_cost_usd)}{row.cost_incomplete && <small>Incomplete</small>}</td></>}
      <td className="row-end"><Link className="icon-button" href={base + "/investigations/" + row.id} aria-label={"Open " + caseName(row)}><ArrowUpRight size={16} /></Link></td>
    </tr>)}</tbody>
  </table></div>;
}

export function Investigations() {
  const { admin, user } = useWorkspace();
  const overview = useAPI<Overview>("admin/overview", admin);
  const bankCases = useAPI<Case[]>("portal/cases", !admin);
  const query = admin ? overview : bankCases;
  const records = useBankRecords(bankCases.data, !admin, user.id);
  const rows = admin ? overview.data?.cases || [] : bankCases.data?.map((row) => caseWithActivity(row, records.data?.cases[row.id])) || [];
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [scope, setScope] = useState("");
  const statuses = [...new Set(rows.map((row) => row.status))].sort();
  const filtered = rows.filter((row) =>
    sameText(search, row.id, row.city_case_id, row.bank, label(row.current_operation)) &&
    (!status || (status === "evidence" ? row.needs_evidence : row.status === status)) &&
    (!scope || row.bank === scope));
  return <div className="page">
    <PageHeader title="Investigations" description={admin ? "Review recorded cases across simulation runs." : "Cases originating at or involving " + user.bank + "."} />
    <ErrorBox error={query.error} retry={() => void query.refetch()} />
    <section className="surface">
      <div className="toolbar">
        <SearchField value={search} onChange={setSearch} placeholder="Search case ID or operation" />
        <Filter name="Investigation status" value={status} onChange={setStatus}>
          <option value="">All statuses</option>{!admin && <option value="evidence">Evidence required</option>}
          {statuses.map((value) => <option key={value} value={value}>{label(value)}</option>)}
        </Filter>
        <Filter name="Originating bank" value={scope} onChange={setScope}>
          <option value="">All origins</option>
          {BANKS.map((bank) => <option key={bank.id} value={bank.id}>{bank.id}</option>)}
        </Filter>
        {query.data && <span className="toolbar-count">{filtered.length} {filtered.length === 1 ? "case" : "cases"}</span>}
      </div>
      {query.isPending || (status === "evidence" && records.isPending) ? <Loading /> : query.data && <CaseTable rows={filtered} compact={admin} empty={rows.length ? "No cases match these filters" : undefined} />}
    </section>
  </div>;
}

export function CaseList({ rows }: { rows: Case[] }) {
  const { base } = useWorkspace();
  return <div className="stack-list">{rows.map((row) => <Link key={row.id} className="stack-row" href={base + "/investigations/" + row.id}>
    <span className="grow"><strong title={caseName(row)}>{caseName(row)}</strong><small>{row.bank}{row.current_operation ? " · " + label(row.current_operation) : ""}</small></span>
    <Status value={row.status} /><ChevronRight className="muted" size={15} />
  </Link>)}</div>;
}
