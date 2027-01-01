"use client";

import { useEffect, useRef, useState } from "react";
import { Activity, Building2, Clock3, Radio, Snowflake } from "lucide-react";
import { useWorkspace } from "@/components/dashboard";
import { useAPI, type Failure, type Overview, type RunDetail } from "@/lib/api";
import { BANKS, bdt, clockTime, integer, label, timestamp, usd } from "@/lib/format";
import { CaseList } from "./cases";
import { Details, Empty, ErrorBox, Filter, FlowIcon, Loading, PageHeader, SectionTitle, Status, ViewLink } from "./ui";

function RunControl({ runs, value, onChange }: { runs?: Overview["runs"]; value: string; onChange: (id: string) => void }) {
  return <div className="run-control"><Radio size={16} /><label htmlFor="run-choice">Simulation run</label>
    <select id="run-choice" aria-label="Simulation run" value={value} onChange={(event) => onChange(event.target.value)} disabled={!runs?.length}>
      {!runs?.length && <option value="">No runs available</option>}
      {runs?.map((run, index) => <option key={run.id} value={run.id}>{run.city_run_id}
        {runs.filter((item) => item.city_run_id === run.city_run_id).length > 1 ? " · " + run.id.slice(0, 8) : ""}
        {index === 0 ? " (latest)" : ""}
      </option>)}
    </select>
  </div>;
}

function Stream({ run, expanded }: { run?: RunDetail; expanded: boolean }) {
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(40);
  const [newEvent, setNewEvent] = useState<string>();
  const lastEvent = useRef<string | null>(null);
  const { base } = useWorkspace();
  const latest = run?.events.at(-1)?.id;
  useEffect(() => {
    if (!latest) return;
    if (lastEvent.current && latest !== lastEvent.current) setNewEvent(latest);
    lastEvent.current = latest;
  }, [latest]);
  const shown = [...(run?.events || [])].reverse().filter((event) => !filter ||
    (filter === "incoming" && event.kind !== "ACTION_RESULT") ||
    (filter === "response" && event.kind === "ACTION_RESULT") ||
    (filter === "failure" && ["FAILED", "RETRY"].includes(event.status)));
  return <section className="surface stream">
    <SectionTitle title={expanded ? "Event stream" : "Live event stream"}>
      {expanded ? <Filter name="Activity type" value={filter} onChange={setFilter}>
        <option value="">All activity</option><option value="incoming">Incoming events</option>
        <option value="response">Bank responses</option><option value="failure">Processing failures</option>
      </Filter> : <ViewLink href={base + "/live"}>Live Operations</ViewLink>}
    </SectionTitle>
    <div className="stream-key"><span><i className="key-dot incoming" />Incoming</span>
      <span><i className="key-dot response" />Bank response</span><span><i className="key-dot failure" />Processing error</span><span className="stream-timezone">Newest sequence first</span></div>
    {!shown.length ? <Empty kind="clock" title={run ? "No matching activity" : "No run selected"}
      description={run ? "ByteCity events appear here as they are recorded." : "The event stream will populate when a simulation run is recorded."} />
      : <div className="stream-list">{shown.slice(0, expanded ? limit : 8).map((event) => {
        const failed = ["FAILED", "RETRY"].includes(event.status);
        const response = event.kind === "ACTION_RESULT";
        return <details className={"stream-item" + (newEvent === event.id ? " stream-new" : "")} key={event.id}>
          <summary><span className="sequence">#{integer(event.n)}</span><FlowIcon kind={failed ? "failure" : response ? "response" : "incoming"} />
            <span className="stream-copy"><strong>{label(event.kind)}</strong><small>{response ? "ByteCity response" : "ByteCity event"}</small></span>
            <Status value={event.status} />
          </summary>
          <div className="stream-detail"><Details fields={[
            ["Sequence", integer(event.n)], ["Processing status", <Status value={event.status} />],
            ...(response ? [["Bank outcome", "Unavailable in the event feed"] as [string, string]] : []),
            ...(event.error ? [["Processing error", event.error] as [string, string]] : []),
          ]} /></div>
        </details>;
      })}</div>}
    {expanded && shown.length > limit && <div className="section-foot"><button className="text-button" onClick={() => setLimit(limit + 40)}>Show older activity</button></div>}
  </section>;
}

function RunSidebar({ run, errors, expanded }: { run?: RunDetail; errors?: Failure[]; expanded: boolean }) {
  const { base } = useWorkspace();
  const faults = errors?.filter((error) => error.category !== "BANK_REJECTION");
  const rejections = errors?.filter((error) => error.category === "BANK_REJECTION");
  const ready = run?.events.some((event) => event.kind === "RUN_STARTED" && event.status === "DONE");
  const active = run?.freezes.filter((freeze) => freeze.status === "ACTIVE");
  return <aside className="operations-rail">
    <section className="surface">
      <SectionTitle title="Bank connections"><Building2 size={16} className="muted" /></SectionTitle>
      <div className="connection-list">{BANKS.map((bank) => <div className="connection-row" key={bank.id}>
        <span className="bank-code">{bank.id}</span><span className="grow">{bank.name}</span>
        <Status value={ready ? "CONNECTED" : undefined} />
      </div>)}</div>
      {run && <p className="section-foot muted">{ready ? "All five connected when the run started." : "Individual connection states are unavailable."}</p>}
    </section>
    <section className="surface">
      <SectionTitle title="Exceptions"><ViewLink href={base + "/failures"}>Failures</ViewLink></SectionTitle>
      <div className="outcome-list">
        <div><span>Recent operational errors</span><strong>{integer(faults?.length)}</strong></div>
        <div><span>Recent bank rejections</span><strong>{integer(rejections?.length)}</strong></div>
        {errors?.slice(0, 3).map((error) => <div key={error.id} className="exception-line">
          <span title={error.message}>{error.category === "BANK_REJECTION" ? label(error.message) : label(error.category)}</span><time title={timestamp(error.created_at)}>{clockTime(error.created_at)}</time>
        </div>)}
      </div>
    </section>
    {expanded && <section className="surface">
      <SectionTitle title="Active freezes"><span className="count">{integer(active?.length)}</span></SectionTitle>
      {active?.length ? <div className="stack-list">{active.slice(0, 6).map((freeze) => <div className="stack-row" key={freeze.id}>
        <span className="grow"><strong>{freeze.id}</strong><small>Expires {timestamp(freeze.expires_at)}</small></span><Status value={freeze.kind} />
      </div>)}</div> : <p className="section-foot muted">{run ? "No active freeze records in this run." : "Select a run to see its freezes."}</p>}
    </section>}
  </aside>;
}

export function Operations({ expanded = false }: { expanded?: boolean }) {
  const { base, selectedRun, setSelectedRun } = useWorkspace();
  const overview = useAPI<Overview>("admin/overview");
  const errors = useAPI<Failure[]>("admin/errors");
  const runs = overview.data?.runs;
  const current = runs?.find((run) => run.id === selectedRun) || runs?.find((run) => run.status === "RUNNING") || runs?.[0];
  const live = useAPI<RunDetail>("debug/runs/" + (current?.id || "none"), !!current);
  const run = live.data;
  const runErrors = current && errors.data?.filter((error) => error.run_uuid === current.id);
  const frozen = run?.freezes.filter((freeze) => freeze.status === "ACTIVE");
  const spend = run?.spend || [];
  const cost = spend.length ? spend.reduce((total, item) => total + (item.cost_usd || 0), 0) : null;
  const pending = run?.events.filter((event) => ["PENDING", "RETRY"].includes(event.status)).length;
  const processed = run?.events.filter((event) => event.status === "DONE").length;
  const bankResponses = run?.events.filter((event) => event.kind === "ACTION_RESULT").length;
  const active = overview.data?.cases.filter((row) => row.status === "OPEN") || [];
  const outcomes = new Map<string, number>();
  overview.data?.cases.filter((row) => row.status !== "OPEN").forEach((row) => outcomes.set(row.status, (outcomes.get(row.status) || 0) + 1));
  return <div className="page">
    <PageHeader title={expanded ? "Live Operations" : "Command Center"} description={expanded ? "Monitor the event queue, bank responses, and freezes for a selected run." : "Monitor autonomous fraud response across the five-bank network."}>
      <RunControl runs={runs} value={current?.id || ""} onChange={setSelectedRun} />
    </PageHeader>
    <ErrorBox error={overview.error} retry={() => void overview.refetch()} />
    <ErrorBox error={live.error} retry={() => void live.refetch()} />
    <ErrorBox error={errors.error} retry={() => void errors.refetch()} />
    <section className="run-strip" aria-label="Selected run summary">
      <div className="clock-pane">
        <span className="metric-title"><Clock3 size={15} /> City clock</span><strong className="clock-value">{clockTime(run?.clock.starts_at)}</strong>
        <small title={timestamp(run?.clock.starts_at)}>{run?.clock.starts_at ? "Scheduled city start · Dhaka" : "City time unavailable"}</small>
      </div>
      <div className="run-pane"><span className="metric-title"><Activity size={15} /> Run status</span><Status value={run?.status || current?.status} />
        <small>{run ? "Last processed sequence " + integer(run.last_event_n) : "No sequence available"}</small></div>
      <div className="run-pane"><span className="metric-title"><Snowflake size={15} /> Active freezes</span>
        <strong>{integer(frozen?.length)}</strong><small>Amounts unavailable by run</small></div>
      <div className="run-pane cost-pane"><span className="metric-title">Model expenditure</span>
        <strong>{usd(cost)}</strong><small>{spend.length ? "Recorded estimate · coverage unknown" : "No usage recorded for this run"}</small></div>
    </section>
    {current && live.isPending && <Loading>Loading run activity…</Loading>}
    {expanded && <section className="event-counts" aria-label="Event processing">
      <div><span>Events received</span><strong>{integer(run?.events.length)}</strong></div>
      <div><span>Processed</span><strong>{integer(processed)}</strong></div>
      <div><span>Pending / retry</span><strong>{integer(pending)}</strong></div>
      <div><span title="All events with a status other than processed, including failures">Queue depth</span><strong>{integer(run?.queue_depth)}</strong></div>
      <div><span title="Outbound requests are unavailable in the run inspection API">Action requests</span><strong>—</strong></div>
      <div><span>Bank responses</span><strong>{integer(bankResponses)}</strong></div>
    </section>}
    <div className="operations-grid">
      <div className="operations-main">
        <Stream key={current?.id || "no-run"} run={run} expanded={expanded} />
        {!expanded && <section className="surface">
          <SectionTitle title="Active investigations · all runs"><ViewLink href={base + "/investigations"}>All cases</ViewLink></SectionTitle>
          {active.length ? <CaseList rows={active.slice(0, 5)} /> : <Empty title="No active investigations recorded" />}
        </section>}
      </div>
      <div className="operations-rail">
        <RunSidebar run={run} errors={runErrors} expanded={expanded} />
        {!expanded && <section className="surface">
          <SectionTitle title="Recorded totals · all runs" />
          <div className="outcome-list">
            <div><span>Active frozen amount</span><strong>{bdt(overview.data?.frozen_amount)}</strong></div>
            {[...outcomes].map(([status, count]) => <div key={status}><span>{label(status)}</span><strong>{integer(count)}</strong></div>)}
          </div>
        </section>}
      </div>
    </div>
  </div>;
}
