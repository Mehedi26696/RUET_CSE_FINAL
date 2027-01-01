"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  Clock3,
  FileWarning,
  LayoutDashboard,
  LogOut,
  Megaphone,
  Network,
  Search,
  ShieldCheck,
  Users,
  Wallet,
  AlertCircle,
  X,
  RefreshCw,
} from "lucide-react";
import {
  api,
  APIError,
  useAPI,
  User,
  Case,
  CaseDetail,
  Overview,
  Failure,
  Notice,
  BankDocument,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { MoneyMap } from "./money-map";

function Status({ value }: { value: string }) {
  return (
    <span
      className={`status ${["APPROVED", "ACTIVE", "RUNNING", "RECOVERED", "PERMANENT"].includes(value) ? "positive" : ["SUSPENDED", "FAILED", "LOST"].includes(value) ? "negative" : ""}`}
    >
      <i />
      {value.replaceAll("_", " ").toLowerCase()}
    </span>
  );
}
function Empty({ children }: { children: React.ReactNode }) {
  return (
    <div className="empty">
      <ShieldCheck size={28} />
      <p>{children}</p>
    </div>
  );
}
function ErrorBox({ error }: { error?: Error | null }) {
  return error ? (
    <div className="error-box" role="alert">
      <AlertCircle size={17} />
      {error.message}
    </div>
  ) : null;
}
const money = (value: number) => `৳ ${value.toLocaleString()}`;

export function Dashboard({ admin = false }: { admin?: boolean }) {
  const router = useRouter(),
    client = useQueryClient();
  const me = useAPI<User>("auth/me");
  const [view, setView] = useState("overview"),
    [search, setSearch] = useState(""),
    [selected, setSelected] = useState<string | null>(null),
    [actionError, setActionError] = useState<Error | null>(null);
  const allowed =
    !!me.data &&
    me.data.status === "APPROVED" &&
    me.data.role === (admin ? "ADMIN" : "OFFICER");
  const overview = useAPI<Overview>("admin/overview", allowed && admin);
  const bankCases = useAPI<Case[]>("portal/cases", allowed && !admin);
  const officers = useAPI<User[]>(
    "admin/banks",
    allowed && admin && view === "banks",
  );
  const failures = useAPI<Failure[]>("admin/errors", allowed && admin);
  const notices = useAPI<Notice[]>(
    "portal/notices",
    allowed && !admin && view === "notices",
  );
  const documents = useAPI<BankDocument[]>(
    "portal/documents",
    allowed && !admin && view === "documents",
  );
  const detail = useAPI<CaseDetail>(
    `${admin ? "admin" : "portal"}/cases/${selected}`,
    allowed && !!selected,
  );
  useEffect(() => {
    if (me.error?.status === 401) router.replace("/login");
  }, [me.error, router]);
  const rows = (admin ? overview.data?.cases : bankCases.data) || [];
  const cases = rows.filter((c) =>
    `${c.city_case_id || c.id} ${c.bank} ${c.status}`
      .toLowerCase()
      .includes(search.toLowerCase()),
  );
  async function mutate(path: string, method: string, body?: unknown) {
    try {
      setActionError(null);
      await api(path, method, body);
      await client.invalidateQueries();
    } catch (e) {
      setActionError(e instanceof Error ? e : new Error("Action failed"));
    }
  }
  const nav = [
    { id: "overview", label: "Overview", icon: LayoutDashboard },
    { id: "cases", label: "Investigations", icon: Search },
    ...(admin
      ? [
          { id: "banks", label: "Bank access", icon: Users },
          { id: "errors", label: "Failures & alerts", icon: FileWarning },
          { id: "costs", label: "Model usage", icon: Wallet },
        ]
      : [
          { id: "documents", label: "Rule library", icon: BookOpen },
          { id: "notices", label: "Bank notices", icon: Megaphone },
        ]),
  ];
  if (me.isLoading) return <div className="empty">Opening your workspace…</div>;
  if (me.data && !allowed)
    return (
      <main className="access-pending">
        <ShieldCheck size={40} />
        <h1>
          {me.data.status === "PENDING"
            ? "Your access is under review"
            : "Workspace access unavailable"}
        </h1>
        <p>An administrator manages your bank portal access.</p>
        <Button
          onClick={async () => {
            await api("auth/logout", "POST");
            router.replace("/login");
          }}
        >
          Back to sign in
        </Button>
      </main>
    );
  return (
    <div className="workspace">
      <aside className="sidebar">
        <Link className="brand" href={admin ? "/admin" : "/portal"}>
          <span className="brand-icon">
            <Clock3 size={21} />
          </span>
          golden<span>hour</span>
        </Link>
        <div className="workspace-label">
          {admin ? "COMMAND CENTER" : `${me.data?.bank || "BANK"} WORKSPACE`}
        </div>
        <nav>
          {nav.map((item) => (
            <button
              key={item.id}
              className={view === item.id ? "active" : ""}
              onClick={() => {
                setView(item.id);
                setSelected(null);
              }}
            >
              <item.icon size={18} />
              {item.label}
              {view === item.id && <ChevronRight size={14} />}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="autonomous">
            <span className="live-dot" />
            Autonomous response
            <p>
              Investigations run independently
              <br />
              of portal availability.
            </p>
          </div>
          <div className="user">
            <span className="avatar">
              {admin ? "AD" : me.data?.bank?.slice(0, 2)}
            </span>
            <div>
              <strong>{admin ? "Administrator" : "Bank officer"}</strong>
              <small>{me.data?.email}</small>
            </div>
            <button
              aria-label="Sign out"
              onClick={async () => {
                await api("auth/logout", "POST");
                router.replace("/login");
              }}
            >
              <LogOut size={17} />
            </button>
          </div>
        </div>
      </aside>
      <div className="workspace-body">
        <header className="topbar">
          <div>
            <span className="muted">Workspace</span>
            <ChevronRight size={14} />
            <strong>{nav.find((n) => n.id === view)?.label}</strong>
          </div>
          <div>
            <span className="top-badge">
              <ShieldCheck size={14} />{" "}
              {admin ? "Admin access" : `${me.data?.bank} · approved`}
            </span>
            <button
              aria-label="Refresh data"
              onClick={() => client.invalidateQueries()}
            >
              <RefreshCw size={16} />
            </button>
          </div>
        </header>
        <main className="main-content">
          <div className="page-heading">
            <div>
              <span className="eyebrow">
                GOLDEN HOUR / {admin ? "ADMINISTRATION" : "FRAUD OPERATIONS"}
              </span>
              <h1>
                {view === "overview"
                  ? "Your response, at a glance"
                  : nav.find((n) => n.id === view)?.label}
              </h1>
              <p className="muted">
                {view === "overview"
                  ? "A clear view of every investigation, every bank, and every action."
                  : "Evidence, actions and outcomes in one place."}
              </p>
            </div>
            <div className="live-label">
              <span className="live-dot" /> Updates every 5s
            </div>
          </div>
          <ErrorBox
            error={me.error || overview.error || bankCases.error || actionError}
          />
          {view === "overview" && (
            <>
              <section className="metrics">
                {[
                  {
                    label: "Investigations",
                    value: rows.length,
                    icon: Search,
                    sub: "Across your visible cases",
                  },
                  {
                    label: admin ? "Funds protected" : "Open cases",
                    value: admin
                      ? money(overview.data?.frozen_amount || 0)
                      : rows.filter((c) => c.status === "OPEN").length,
                    icon: ShieldCheck,
                    sub: admin
                      ? "Active bank freezes"
                      : "Currently being investigated",
                  },
                  {
                    label: admin ? "Active runs" : "Resolved cases",
                    value: admin
                      ? overview.data?.runs.filter(
                          (r) => r.status === "RUNNING",
                        ).length || 0
                      : rows.filter((c) => c.status !== "OPEN").length,
                    icon: Activity,
                    sub: admin
                      ? "Connected City sessions"
                      : "Recorded final outcomes",
                  },
                  {
                    label: "Estimated model cost",
                    value: `$${(admin ? overview.data?.total_cost_usd || 0 : rows.reduce((s, c) => s + (c.estimated_cost_usd || 0), 0)).toFixed(4)}`,
                    icon: Wallet,
                    sub:
                      overview.data?.unpriced_calls ||
                      rows.some((c) => c.cost_incomplete)
                        ? "Some calls have no configured price"
                        : `BDT ৳${(admin ? overview.data?.total_cost_bdt || 0 : rows.reduce((s, c) => s + (c.estimated_cost_bdt || 0), 0)).toFixed(4)} · indicative`,
                  },
                ].map((metric) => (
                  <article className="metric" key={metric.label}>
                    <div>
                      <span>{metric.label}</span>
                      <metric.icon size={18} />
                    </div>
                    <strong>{metric.value}</strong>
                    <small>{metric.sub}</small>
                  </article>
                ))}
              </section>
              <section className="response-banner">
                <div className="banner-icon">
                  <Network size={23} />
                </div>
                <div>
                  <h3>Connected intelligence. Coordinated response.</h3>
                  <p>
                    Follow traced funds across Byte City while each bank’s rules
                    stay in force.
                  </p>
                </div>
                <span className="banner-banks">
                  BCB <i /> DOEL <i /> NEON <i /> OHB <i /> SKY
                </span>
              </section>
            </>
          )}
          {(view === "overview" || view === "cases") && (
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>
                    {view === "overview"
                      ? "Recent investigations"
                      : "All investigations"}{" "}
                    <span className="count">{cases.length}</span>
                  </h2>
                  <p>Autonomous case progress and recorded outcomes</p>
                </div>
                <label className="search-field">
                  <Search size={16} />
                  <input
                    aria-label="Search cases"
                    placeholder="Search investigations…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </label>
              </div>
              {!cases.length ? (
                <Empty>
                  {search
                    ? "No investigations match your search."
                    : "No investigations yet. Incoming City messages will appear here."}
                </Empty>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Investigation</th>
                        <th>Origin bank</th>
                        <th>Status</th>
                        <th>{admin ? "Record" : "Model cost"}</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {cases.map((c) => (
                        <tr key={c.id}>
                          <td>
                            <strong>
                              {c.city_case_id || c.id.slice(0, 8)}
                            </strong>
                            <small>{c.id.slice(0, 18)}</small>
                          </td>
                          <td>
                            <span className="bank-mark">
                              {c.bank.slice(0, 2)}
                            </span>
                            {c.bank}
                          </td>
                          <td>
                            <Status value={c.status} />
                          </td>
                          <td>
                            {admin
                              ? "Durable audit trail"
                              : `$${(c.estimated_cost_usd || 0).toFixed(4)}`}
                            {!admin && (
                              <small>
                                ৳{(c.estimated_cost_bdt || 0).toFixed(4)} BDT
                                estimate
                              </small>
                            )}
                          </td>
                          <td>
                            <button
                              className="table-action"
                              aria-label={`Open case ${c.city_case_id || c.id}`}
                              onClick={() => setSelected(c.id)}
                            >
                              <ArrowUpRight size={17} />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
          {view === "overview" && admin && (
            <div className="two-columns">
              <section className="panel">
                <div className="panel-heading">
                  <h2>City sessions</h2>
                  <Activity size={17} />
                </div>
                {!overview.data?.runs.length ? (
                  <Empty>No runs connected.</Empty>
                ) : (
                  overview.data.runs.map((run) => (
                    <div className="list-row" key={run.id}>
                      <div>
                        <strong>{run.city_run_id}</strong>
                        <small>
                          Event cursor {run.last_event_n} · {run.id.slice(0, 8)}
                        </small>
                      </div>
                      <Status value={run.status} />
                    </div>
                  ))
                )}
              </section>
              <section className="panel">
                <div className="panel-heading">
                  <h2>Latest failures</h2>
                  <FileWarning size={17} />
                </div>
                {!failures.data?.length ? (
                  <Empty>No failures recorded.</Empty>
                ) : (
                  failures.data.slice(0, 4).map((f) => (
                    <div className="list-row" key={f.id}>
                      <div>
                        <strong>{f.category}</strong>
                        <small>{f.message}</small>
                      </div>
                    </div>
                  ))
                )}
              </section>
            </div>
          )}
          {view === "banks" && (
            <section className="panel">
              <div className="panel-heading">
                <h2>Officer access requests</h2>
                <span className="muted">Changes apply immediately</span>
              </div>
              <ErrorBox error={officers.error} />
              {!officers.data?.length ? (
                <Empty>No bank officer accounts.</Empty>
              ) : (
                officers.data.map((officer) => (
                  <div className="list-row" key={officer.id}>
                    <div>
                      <strong>{officer.email}</strong>
                      <small>{officer.bank}</small>
                    </div>
                    <Status value={officer.status} />
                    <Button
                      variant="outline"
                      onClick={() =>
                        mutate(`admin/banks/${officer.id}`, "PATCH", {
                          status:
                            officer.status === "APPROVED"
                              ? "SUSPENDED"
                              : "APPROVED",
                        })
                      }
                    >
                      {officer.status === "APPROVED" ? "Suspend" : "Approve"}
                    </Button>
                  </div>
                ))
              )}
            </section>
          )}
          {view === "errors" && (
            <section className="panel">
              <div className="panel-heading">
                <h2>Failure log</h2>
              </div>
              <ErrorBox error={failures.error} />
              {!failures.data?.length ? (
                <Empty>No failures recorded.</Empty>
              ) : (
                failures.data.map((f) => (
                  <div className="list-row" key={f.id}>
                    <div>
                      <strong>{f.category}</strong>
                      <small>{f.message}</small>
                      <small>{new Date(f.created_at).toLocaleString()}</small>
                    </div>
                  </div>
                ))
              )}
            </section>
          )}
          {view === "costs" && (
            <section className="panel">
              <div className="panel-heading">
                <h2>DeepSeek usage by case</h2>
                <span className="muted">
                  {overview.data?.unpriced_calls || 0} unpriced calls
                </span>
              </div>
              {overview.data && (
                <p
                  className="muted"
                  style={{ padding: "12px 23px", fontSize: 11 }}
                >
                  Indicative conversion: 1 USD = ৳
                  {overview.data.usd_to_bdt.toFixed(2)} · as of{" "}
                  {overview.data.exchange_rate_as_of}
                </p>
              )}
              {!overview.data?.costs.length ? (
                <Empty>Model usage appears after the first inference.</Empty>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Case</th>
                        <th>Actual model</th>
                        <th>Input tokens</th>
                        <th>Output tokens</th>
                        <th>Estimated USD</th>
                        <th>Estimated BDT</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.data.costs.map((c, i) => (
                        <tr key={i}>
                          <td>{c.case_uuid.slice(0, 8)}</td>
                          <td>{c.model}</td>
                          <td>{c.input_tokens}</td>
                          <td>{c.output_tokens}</td>
                          <td>${c.cost_usd.toFixed(6)}</td>
                          <td>৳{c.cost_bdt.toFixed(4)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
          {view === "documents" && (
            <section className="panel">
              <div className="panel-heading">
                <h2>Official bank rule library</h2>
                <span className="muted">Read only · CN-01 precedence</span>
              </div>
              <ErrorBox error={documents.error} />
              {documents.data?.map((doc) => (
                <details className="document" key={doc.id}>
                  <summary>
                    <BookOpen size={17} />
                    <div>
                      <strong>{doc.title}</strong>
                      <small>
                        {doc.id} · Effective {doc.effective}
                      </small>
                    </div>
                    <ChevronRight size={16} />
                  </summary>
                  <pre>
                    {doc.body ||
                      doc.extracted_text ||
                      "This document requires PDF extraction."}
                  </pre>
                </details>
              ))}
            </section>
          )}
          {view === "notices" && (
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Live bank notices</h2>
                  <p>
                    Included in the next customer triage. Notices cannot
                    authorize freezes.
                  </p>
                </div>
              </div>
              <form
                className="notice-form"
                onSubmit={async (e) => {
                  e.preventDefault();
                  const form = e.currentTarget;
                  const text = new FormData(form).get("text");
                  await mutate("portal/notices", "POST", { text });
                  form.reset();
                }}
              >
                <textarea
                  name="text"
                  required
                  maxLength={2000}
                  placeholder="Write a short operational notice…"
                  aria-label="New notice"
                />
                <Button type="submit">
                  <Megaphone size={16} /> Publish notice
                </Button>
              </form>
              <ErrorBox error={notices.error} />
              {notices.data?.map((notice) => (
                <NoticeEditor key={notice.id} notice={notice} mutate={mutate} />
              ))}
            </section>
          )}
          <footer className="workspace-footer">
            <span>
              <ShieldCheck size={13} /> Golden Hour · Evidence-led fraud
              response
            </span>
            <span>BYTE CITY / RUET 2K27</span>
          </footer>
        </main>
      </div>
      {selected && (
        <div className="modal-backdrop" onClick={() => setSelected(null)}>
          <section
            className="case-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="case-title"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="panel-heading">
              <div>
                <span className="eyebrow">INVESTIGATION RECORD</span>
                <h2 id="case-title">
                  {detail.data?.city_case_id || selected.slice(0, 8)}
                </h2>
              </div>
              <button
                aria-label="Close case details"
                onClick={() => setSelected(null)}
              >
                <X size={20} />
              </button>
            </div>
            <ErrorBox error={detail.error} />
            {detail.data ? (
              <>
                <div className="detail-heading">
                  <h3>Money Map</h3>
                  <Status
                    value={
                      detail.data.progress.guarding_freeze
                        ? "MONEY_HELD"
                        : detail.data.status
                    }
                  />
                </div>
                {detail.data.message && (
                  <p className="step-message">“{detail.data.message}”</p>
                )}
                {detail.data.progress.stolen > 0 && (
                  <p>
                    <strong>{money(detail.data.progress.held)}</strong> held of{" "}
                    {money(detail.data.progress.stolen)} reported stolen
                  </p>
                )}
                <MoneyMap hops={detail.data.hops} />
                <h3>Bank freezes</h3>
                {!detail.data.freezes.length && (
                  <p className="muted">
                    {admin ? "No freezes." : "No freezes at your bank."}
                  </p>
                )}
                {detail.data.freezes.map((f) => (
                  <div className="list-row" key={f.id}>
                    <div>
                      <strong>
                        {f.account_id} · {money(f.amount)}
                      </strong>
                      <small>
                        {f.basis} · {f.kind}
                      </small>
                    </div>
                    <Status value={f.status} />
                  </div>
                ))}
                <h3>Audit timeline</h3>
                <ol className="timeline">
                  {detail.data.timeline.map((step) => (
                    <li key={step.id}>
                      <CheckCircle2 size={17} />
                      <div>
                        <strong>{step.kind.replaceAll("_", " ")}</strong>
                        <p>{step.summary}</p>
                        {step.reasons.map((reason) => (
                          <p className="step-detail" key={reason}>
                            <b>Why</b> {reason}
                          </p>
                        ))}
                        {step.result && (
                          <p className="step-detail">
                            <b>Result</b>{" "}
                            {step.result.replaceAll("_", " ").toLowerCase()}
                          </p>
                        )}
                        {step.basis.length > 0 && (
                          <p className="step-detail">
                            <b>Rule</b> {step.basis.join(", ")}
                          </p>
                        )}
                        {step.evidence.length > 0 && (
                          <p className="step-detail">
                            <b>Evidence</b>{" "}
                            {[...new Set(step.evidence)].join(", ")}
                          </p>
                        )}
                        {step.uncertain && (
                          <p className="step-detail unsure">
                            <b>Unsure</b> {step.uncertain}
                          </p>
                        )}
                        {step.message_to_caller && (
                          <p className="step-message">
                            “{step.message_to_caller}”
                          </p>
                        )}
                        {step.correction_influenced && (
                          <small>
                            Officer correction informed this decision
                          </small>
                        )}
                        <small>
                          {new Date(step.created_at).toLocaleString()}
                        </small>
                      </div>
                    </li>
                  ))}
                </ol>
                <h3>Linked investigations</h3>
                {!detail.data.linked_cases.length && (
                  <p className="muted">No shared suspect accounts found.</p>
                )}
                {detail.data.linked_cases.map((id) => (
                  <Button
                    variant="outline"
                    key={id}
                    onClick={() => setSelected(id)}
                  >
                    {id.slice(0, 8)}
                    <ArrowUpRight size={14} />
                  </Button>
                ))}
                {!admin && (
                  <>
                    <h3>Officer correction</h3>
                    <form
                      className="notice-form"
                      onSubmit={async (e) => {
                        e.preventDefault();
                        const form = e.currentTarget;
                        await mutate(
                          `portal/cases/${selected}/corrections`,
                          "POST",
                          {
                            explanation: new FormData(form).get("explanation"),
                            tags: [],
                          },
                        );
                        form.reset();
                      }}
                    >
                      <textarea
                        name="explanation"
                        minLength={8}
                        required
                        maxLength={4000}
                        aria-label="Correction explanation"
                        placeholder="Explain what the decision missed. This informs future investigations."
                      />
                      <Button type="submit" variant="outline">
                        Record correction
                      </Button>
                    </form>
                    <ErrorBox error={actionError} />
                  </>
                )}
              </>
            ) : (
              !detail.error && <Empty>Loading investigation…</Empty>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

function NoticeEditor({
  notice,
  mutate,
}: {
  notice: Notice;
  mutate: (path: string, method: string, body?: unknown) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false),
    [text, setText] = useState(notice.text);
  return (
    <div className="list-row">
      <div className="grow">
        {editing ? (
          <textarea
            aria-label="Edit notice"
            value={text}
            maxLength={2000}
            onChange={(e) => setText(e.target.value)}
          />
        ) : (
          <p>{notice.text}</p>
        )}
      </div>
      <Button
        variant="ghost"
        onClick={async () => {
          if (editing)
            await mutate(`portal/notices/${notice.id}`, "PUT", { text });
          setEditing(!editing);
        }}
      >
        {editing ? "Save" : "Edit"}
      </Button>
      <Button
        variant="ghost"
        onClick={() => mutate(`portal/notices/${notice.id}`, "DELETE")}
      >
        Delete
      </Button>
    </div>
  );
}
