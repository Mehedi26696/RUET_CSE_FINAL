"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ArrowUpRight, BookOpenText, FileText, Pencil, Plus, Snowflake, Trash2 } from "lucide-react";
import { useWorkspace } from "@/components/dashboard";
import { Button } from "@/components/ui/button";
import { api, useAPI, type BankDocument, type Case, type Notice } from "@/lib/api";
import { bdt, caseName, integer, label, sameText, timestamp } from "@/lib/format";
import { bankFreezes, caseWithActivity, useBankRecords } from "@/lib/portal-records";
import { CaseList, CaseTable } from "./cases";
import { Confirm, Details, Dialog, Empty, ErrorBox, Filter, Loading, PageHeader, SearchField, SectionTitle, Status, Success, ViewLink } from "./ui";

export function OfficerOverview() {
  const { base, user } = useWorkspace();
  const cases = useAPI<Case[]>("portal/cases");
  const records = useBankRecords(cases.data, true, user.id);
  const freezes = bankFreezes(records.data);
  const decorated = cases.data?.map((row) => caseWithActivity(row, records.data?.cases[row.id]));
  const active = decorated?.filter((row) => row.status === "OPEN");
  const evidence = active?.filter((row) => row.needs_evidence);
  const outcomes = cases.data?.filter((row) => row.status !== "OPEN");
  const recent = decorated?.filter((row) => row.current_operation).sort((left, right) =>
    (right.last_activity_at || right.created_at).localeCompare(left.last_activity_at || left.created_at)).slice(0, 5);
  const frozen = freezes?.filter((freeze) => freeze.status === "ACTIVE");
  return <div className="page">
    <PageHeader title="Overview" description={"Investigation activity and frozen funds for " + user.bank + "."}>
      <Link className="button button-primary" href={base + "/investigations"}>Open investigations <ArrowUpRight size={16} /></Link>
    </PageHeader>
    <ErrorBox error={cases.error || records.error} retry={() => { void cases.refetch(); if (cases.data) void records.refetch(); }} />
    {!!records.data?.unreadable && <p className="coverage-note" role="status">{records.data.unreadable} case records could not be read. Evidence and freeze totals are partial.</p>}
    <div className="bank-overview-summary">
      <section className="ledger-summary"><div><span>Active investigations</span><strong>{integer(active?.length)}</strong></div>
        <div><span>Evidence required</span><strong className={evidence?.length ? "warn-text" : ""}>{integer(records.data ? evidence?.length : undefined)}</strong></div>
        <div><span>Recorded outcomes</span><strong>{integer(outcomes?.length)}</strong></div>
      </section>
      <Link href={base + "/frozen-funds"} className="bank-funds">
        <span><Snowflake size={17} /> Active frozen funds <ArrowUpRight size={16} /></span>
        <strong>{bdt(frozen?.reduce((total, freeze) => total + freeze.amount, 0))}</strong>
        <small>{frozen ? integer(frozen.length) + " active freezes across listed cases" : records.isFetching ? "Reading authorized case records" : "Freeze data unavailable"}</small>
      </Link>
    </div>
    {cases.isPending && <Loading>Loading bank investigations…</Loading>}
    <section className="surface officer-active">
      <SectionTitle title="Active investigations"><ViewLink href={base + "/investigations"}>All cases</ViewLink></SectionTitle>
      {cases.data && <CaseTable rows={[...(evidence || []), ...(active?.filter((row) => !row.needs_evidence) || [])].slice(0, 8)} compact empty="No active cases involve your bank" />}
    </section>
    <div className="officer-lower">
      <section className="surface"><SectionTitle title="Recent outcomes" />
        {outcomes?.length ? <CaseList rows={outcomes.slice(0, 5)} /> : <Empty title="No outcomes recorded" />}
      </section>
      <section className="surface"><SectionTitle title="Recent case activity" />
        {cases.data && records.isPending ? <Loading /> : recent?.length ? <div className="stack-list">{recent.map((row) => <Link className="stack-row" href={base + "/investigations/" + row.id} key={row.id}>
          <span className="grow"><strong>{label(row.current_operation)}</strong><small>{caseName(row)}</small></span>
          <time className="muted">{timestamp(row.last_activity_at || row.created_at)}</time>
        </Link>)}</div> : <Empty title="No case activities recorded" />}
      </section>
    </div>
  </div>;
}

export function FrozenFunds() {
  const { base, user } = useWorkspace();
  const cases = useAPI<Case[]>("portal/cases");
  const records = useBankRecords(cases.data, true, user.id);
  const freezes = bankFreezes(records.data);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [kind, setKind] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const selected = freezes?.find((freeze) => (freeze.record_id || freeze.id) === selectedId);
  const names = new Map(cases.data?.map((row) => [row.id, caseName(row)]));
  const rows = freezes?.filter((freeze) => (!status || freeze.status === status) && (!kind || freeze.kind === kind) &&
    sameText(search, freeze.id, freeze.account_id, freeze.case_uuid, freeze.basis, names.get(freeze.case_uuid)));
  const active = freezes?.filter((freeze) => freeze.status === "ACTIVE");
  return <div className="page">
    <PageHeader title="Frozen Funds" description="Monitor your bank’s freezes across the latest visible cases." />
    <ErrorBox error={records.error || cases.error} retry={() => { void cases.refetch(); if (cases.data) void records.refetch(); }} />
    {!!records.data?.unreadable && <p className="coverage-note" role="status">{records.data.unreadable} case records could not be read. Freeze totals are partial.</p>}
    <section className="freeze-ledger"><span><Snowflake size={17} /> Active frozen amount</span><strong>{bdt(active?.reduce((sum, freeze) => sum + freeze.amount, 0))}</strong>
      <small>{active ? integer(active.length) + " active freeze records" : "Freeze data unavailable"}</small></section>
    <section className="surface">
      <div className="toolbar">
        <SearchField value={search} onChange={setSearch} placeholder="Search freeze, account or case ID" />
        <Filter value={status} onChange={setStatus} name="Freeze status"><option value="">All statuses</option>
          {["ACTIVE", "UNDER_REVIEW", "LAPSED", "RELEASED"].map((value) => <option key={value} value={value}>{label(value)}</option>)}</Filter>
        <Filter value={kind} onChange={setKind} name="Freeze type"><option value="">All freeze types</option><option value="TEMPORARY">Temporary</option><option value="PERMANENT">Permanent</option></Filter>
      </div>
      {cases.isPending || (cases.data && records.isPending) ? <Loading>Reading freeze records from authorized cases…</Loading> : rows?.length ? <div className="table-wrap"><table>
        <thead><tr><th>Freeze ID</th><th>Account</th><th>Case</th><th className="num">Amount</th><th>Type</th><th>Status</th><th>Expires (Dhaka)</th><th>Policy</th></tr></thead>
        <tbody>{rows.map((freeze) => <tr key={freeze.record_id || freeze.id}>
          <td><button className="text-button" onClick={() => setSelectedId(freeze.record_id || freeze.id)}>{freeze.id}</button></td>
          <td>{freeze.account_id}</td><td><Link className="table-link" href={base + "/investigations/" + freeze.case_uuid}>{names.get(freeze.case_uuid) || freeze.case_uuid}</Link></td>
          <td className="num"><strong>{bdt(freeze.amount)}</strong></td><td>{label(freeze.kind)}</td><td><Status value={freeze.status} /></td>
          <td>{timestamp(freeze.expires_at)}</td><td>{freeze.basis ? <Link className="text-button" href={base + "/policies?doc=" + encodeURIComponent(freeze.basis)}>{freeze.basis}</Link> : "—"}</td>
        </tr>)}</tbody>
      </table></div> : rows && <Empty title={freezes?.length ? "No freezes match these filters" : "No freezes recorded in these cases"} />}
    </section>
    {selected && <Dialog title={"Freeze " + selected.id} onClose={() => setSelectedId("")}>
      <Details fields={[["Account", selected.account_id], ["Amount held", bdt(selected.amount)], ["Type", label(selected.kind)],
        ["Status", <Status value={selected.status} />], ["Recorded (Dhaka)", timestamp(selected.created_at)], ["Expiry (Dhaka)", timestamp(selected.expires_at)],
        ["Policy", selected.basis ? <Link className="text-button" href={base + "/policies?doc=" + encodeURIComponent(selected.basis)}>{selected.basis}</Link> : "—"]]} />
      <div className="inspector-section"><h4>Confirmation and release history</h4>
        {selected.history?.length ? <ul className="inspector-list">{selected.history.map((item) => <li key={item.id}>
          <span><strong>{label(item.operation)}</strong><small>{timestamp(item.at)}</small></span><Status value={item.status} />
        </li>)}</ul> : <p>No separate confirmation or release records are available.</p>}
        <ViewLink href={base + "/investigations/" + selected.case_uuid}>Open investigation timeline</ViewLink>
      </div>
    </Dialog>}
  </div>;
}

export function Policies({ documentId }: { documentId?: string }) {
  const { base, user } = useWorkspace();
  const documents = useAPI<BankDocument[]>("portal/documents", true, 30000);
  const [search, setSearch] = useState("");
  const all = documents.data || [];
  const rows = all.filter((document) => sameText(search, document.id, document.title, document.issuer)).sort((left, right) => left.id.localeCompare(right.id));
  const selected = documentId ? all.find((document) => document.id === documentId) : rows[0];
  const supersededBy = selected && all.find((document) => Array.isArray(document.supersedes)
    ? document.supersedes.includes(selected.id) : document.supersedes === selected.id);
  return <div className="page">
    <PageHeader title="Policy Library" description={"Official " + user.bank + " and City Banking Office documents."} />
    <ErrorBox error={documents.error} retry={() => void documents.refetch()} />
    <div className="policy-reader surface">
      <aside className="policy-index" aria-label="Policy document index">
        <SearchField value={search} onChange={setSearch} placeholder="Search policy documents" />
        {documents.isPending ? <Loading /> : !rows.length && documents.data ? <Empty title="No documents found" kind="search" /> : <nav aria-label="Policy documents">
          {rows.map((document) => <Link key={document.id} href={base + "/policies?doc=" + encodeURIComponent(document.id)}
            className={selected?.id === document.id ? "active" : ""} aria-current={selected?.id === document.id ? "page" : undefined}>
            <FileText size={16} /><span><strong>{document.title}</strong><small>{document.id} · {document.issuer}</small></span>
          </Link>)}
        </nav>}
      </aside>
      <article className="policy-document" aria-label="Selected policy">
        {selected ? <div className="document-sheet">
          <div className="document-id"><BookOpenText size={18} /><span>{selected.id}</span></div>
          <h2>{selected.title}</h2>
          <dl><div><dt>Issuer</dt><dd>{selected.issuer}</dd></div><div><dt>Effective date</dt><dd>{selected.effective || "—"}</dd></div>
            {supersededBy && <div><dt>Superseded by</dt><dd><Link className="text-button" href={base + "/policies?doc=" + encodeURIComponent(supersededBy.id)}>{supersededBy.id}</Link></dd></div>}
          </dl>
          {selected.body ? <div className="document-markdown"><Markdown remarkPlugins={[remarkGfm]} disallowedElements={["img"]}>{selected.body}</Markdown></div>
            : selected.extracted_text ? <div className="document-text">{selected.extracted_text}</div> :
            <Empty title="Document text unavailable" description="The library currently contains metadata for this document." />}
        </div> : documents.data && <Empty title={documentId ? "Policy reference unavailable" : "Select a policy"}
          description={documentId ? "This reference is outside your bank’s policy library or has not been recorded." : "Choose a document from the index."} />}
      </article>
    </div>
  </div>;
}

function NoticeDialog({ notice, onClose, onSaved }: { notice: Notice | null; onClose: () => void; onSaved: (text: string) => void }) {
  const [text, setText] = useState(notice?.text || "");
  const query = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => api(notice ? "portal/notices/" + notice.id : "portal/notices", notice ? "PUT" : "POST", { text: text.trim() }),
    onSuccess: () => { void query.invalidateQueries({ queryKey: ["portal/notices"] }); onSaved(notice ? "Notice updated." : "Notice published."); },
  });
  return <Dialog title={notice ? "Edit notice" : "New notice"} onClose={() => { if (!mutation.isPending) onClose(); }}>
    <form className="editor" onSubmit={(event) => { event.preventDefault(); mutation.mutate(); }}>
      <label>Notice text<textarea required value={text} onChange={(event) => setText(event.target.value)} maxLength={2000} rows={7} /></label>
      <div className="editor-counter">{integer(text.length)} / 2,000</div>
      <ErrorBox error={mutation.error} />
      <div className="dialog-actions"><Button type="button" variant="outline" disabled={mutation.isPending} onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={mutation.isPending || !text.trim()}>{mutation.isPending ? "Saving…" : notice ? "Save changes" : "Publish notice"}</Button></div>
    </form>
  </Dialog>;
}

export function BankNotices() {
  const notices = useAPI<Notice[]>("portal/notices");
  const query = useQueryClient();
  const [editor, setEditor] = useState<Notice | "new" | null>(null);
  const [target, setTarget] = useState<Notice | null>(null);
  const [feedback, setFeedback] = useState("");
  const mutation = useMutation({
    mutationFn: (id: string) => api("portal/notices/" + id, "DELETE"),
    onSuccess: (_, id) => {
      query.setQueryData<Notice[]>(["portal/notices"], (rows) => rows?.filter((row) => row.id !== id));
      void query.invalidateQueries({ queryKey: ["portal/notices"] });
      setTarget(null); setFeedback("Notice deleted.");
    },
  });
  return <div className="page">
    <PageHeader title="Bank Notices" description="Publish operational guidance for your bank. Only official policies can authorize financial actions.">
      <Button onClick={() => { setFeedback(""); setEditor("new"); }}><Plus size={17} />New notice</Button>
    </PageHeader>
    <ErrorBox error={notices.error} retry={() => void notices.refetch()} />
    {feedback && <Success>{feedback}</Success>}
    <section className="surface">
      <SectionTitle title="Published notices">{notices.data && <span className="count">{notices.data.length}</span>}</SectionTitle>
      {notices.isPending ? <Loading /> : notices.data?.length ? <div className="notice-list">{notices.data.map((notice) => <article key={notice.id} className="notice-row">
        <div><time className="muted" dateTime={notice.created_at}>{timestamp(notice.created_at)} Dhaka</time><p>{notice.text}</p></div>
        <div className="notice-actions">
          <button className="icon-button" aria-label="Edit notice" onClick={() => { setFeedback(""); setEditor(notice); }}><Pencil size={16} /></button>
          <button className="icon-button" aria-label="Delete notice" onClick={() => { setFeedback(""); mutation.reset(); setTarget(notice); }}><Trash2 size={16} /></button>
        </div>
      </article>)}</div> : notices.data && <Empty title="No notices published" description="Create a notice to share operational guidance with your bank." />}
    </section>
    {editor && <NoticeDialog notice={editor === "new" ? null : editor} onClose={() => setEditor(null)} onSaved={(text) => { setEditor(null); setFeedback(text); }} />}
    {target && <Confirm title="Delete notice" description="This removes the notice from your bank’s operational guidance." action="Delete notice"
      busy={mutation.isPending} error={mutation.error} onClose={() => setTarget(null)} onConfirm={() => mutation.mutate(target.id)} />}
  </div>;
}
