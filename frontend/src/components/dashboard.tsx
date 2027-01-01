"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowLeft,
  ArrowUpRight,
  BookOpen,
  ChevronRight,
  FileWarning,
  Lock,
  LogOut,
  Megaphone,
  Search,
  Users,
  Wallet,
} from "lucide-react";
import { api, useAPI } from "@/lib/api";
import type {
  BankDocument,
  Case,
  CaseDetail,
  Failure,
  Freeze,
  Notice,
  Overview,
  User,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Brand } from "./brand";
import { HeldBar, Money } from "./money";
import { Replay } from "./replay";

const BANKS = ["BCB", "DOEL", "NEON", "OHB", "SKY"];
const GOOD = ["APPROVED", "ACTIVE", "RUNNING", "RECOVERED", "RELEASED"];
const BAD = ["SUSPENDED", "FAILED", "LOST"];
function Status({ value }: { value: string }) {
  const tone = GOOD.includes(value)
    ? "green"
    : BAD.includes(value)
      ? "red"
      : value === "PARTIAL"
        ? "amber"
        : value === "OPEN" || value === "MONEY_HELD"
          ? "blue"
          : "";
  return (
    <span className={`tag ${tone}`}>
      {value.replaceAll("_", " ").toLowerCase()}
    </span>
  );
}
function Bank({ name }: { name: string }) {
  return (
    <span className="bank">
      <i className={`mark-${name.toLowerCase()}`}>{name.slice(0, 2)}</i>
      {name}
    </span>
  );
}
function Empty({ children }: { children: React.ReactNode }) {
  return <div className="empty">{children}</div>;
}
function ErrorBox({ error }: { error?: Error | null }) {
  return error ? (
    <div className="error-box" role="alert">
      <AlertCircle size={17} />
      {error.message}
    </div>
  ) : null;
}
/** An error as the city worded it: "The bank didn't answer. The request may or may not have worked." */
function errorText(message: string): string {
  try {
    return JSON.parse(message).message || message;
  } catch {
    return message
      .split("\n")[0]
      .replace(/ for url '\S*?\/v1\/(\S*)'/, " at $1")
      .replace(/^(Client|Server) error '(\d+) ([^']*)'/, "The city answered $2 $3");
  }
}
const ERROR_NAMES: Record<string, string> = {
  CITY_429: "Too many requests, sent again",
  CITY_503: "Bank down",
  CITY_504: "Bank didn’t answer",
};
const runNumber = (run?: string | null) => parseInt(run?.split("-")[1] || "0", 10);
const statusOf = (c: Pick<Case, "status" | "progress">) =>
  c.status === "OPEN" && c.progress?.guarding_freeze ? "MONEY_HELD" : c.status;

export function Dashboard({ admin = false }: { admin?: boolean }) {
  const router = useRouter(),
    client = useQueryClient();
  const me = useAPI<User>("auth/me");
  const [view, setView] = useState("cases"),
    [search, setSearch] = useState(""),
    [filter, setFilter] = useState("all"),
    [bank, setBank] = useState(""),
    [chosenRun, setChosenRun] = useState<string | null>(null),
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
  const failures = useAPI<Failure[]>(
    "admin/errors",
    allowed && admin && view === "errors",
  );
  const notices = useAPI<Notice[]>(
    "portal/notices",
    allowed && !admin && view === "notices",
  );
  const documents = useAPI<BankDocument[]>(
    "portal/documents",
    allowed && !admin && view === "documents",
  );
  const base = admin ? "admin" : "portal";
  const freezes = useAPI<Freeze[]>(
    `${base}/freezes`,
    allowed && (view === "freezes" || view === "banks"),
  );
  const detail = useAPI<CaseDetail>(
    `${base}/cases/${selected}`,
    allowed && !!selected,
  );
  useEffect(() => {
    if (me.error?.status === 401) router.replace("/login");
  }, [me.error, router]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [selected, view]);
  const all = (admin ? overview.data?.cases : bankCases.data) || [];
  const runs = [...new Set(all.map((c) => c.run).filter(Boolean))] as string[];
  const run = chosenRun ?? runs[0] ?? "";
  const rows = run ? all.filter((c) => c.run === run) : all;
  const cases = rows.filter(
    (c) =>
      (filter === "all" ||
        (filter === "attention"
          ? !!c.flags?.length
          : (filter === "open") === (c.status === "OPEN"))) &&
      (!bank || c.bank === bank) &&
      `${c.city_case_id || c.id} ${c.bank} ${c.status} ${c.message || ""}`
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  const shown = rows.filter((c) => !bank || c.bank === bank);
  const stolen = shown.reduce((sum, c) => sum + (c.progress?.stolen || 0), 0),
    held = shown.reduce((sum, c) => sum + (c.progress?.held || 0), 0);
  const loaded = admin ? !!overview.data : !!bankCases.data;
  async function mutate(path: string, method: string, body?: unknown) {
    try {
      setActionError(null);
      await api(path, method, body);
      await client.invalidateQueries();
      return true;
    } catch (e) {
      setActionError(e instanceof Error ? e : new Error("Action failed"));
      return false;
    }
  }
  async function signOut() {
    await api("auth/logout", "POST");
    client.clear();
    router.replace("/login");
  }
  const nav = [
    { id: "cases", label: "Cases", icon: Search },
    { id: "freezes", label: "Freezes", icon: Lock },
    ...(admin
      ? [
          { id: "banks", label: "Banks", icon: Users },
          { id: "errors", label: "Errors", icon: FileWarning },
          { id: "costs", label: "AI cost", icon: Wallet },
        ]
      : [
          { id: "documents", label: "Bank rules", icon: BookOpen },
          { id: "notices", label: "Notices", icon: Megaphone },
        ]),
  ];
  if (me.isLoading) return <div className="empty">Loading…</div>;
  if (me.data && !allowed)
    return (
      <main className="access-pending">
        <h1>
          {me.data.status === "PENDING"
            ? "Your access is waiting for approval"
            : "You don’t have access to this page"}
        </h1>
        <p className="muted">An administrator manages access.</p>
        <Button onClick={signOut}>Back to sign in</Button>
      </main>
    );
  const current = detail.data;
  return (
    <div className="workspace">
      <aside className="sidebar">
        <Brand />
        <nav>
          {nav.map((item) => (
            <button
              key={item.id}
              className={view === item.id ? "active" : ""}
              aria-label={item.label}
              onClick={() => {
                setView(item.id);
                setSelected(null);
                setActionError(null);
              }}
            >
              <item.icon size={18} />
              <span>{item.label}</span>
            </button>
          ))}
        </nav>
        <div className="user">
          <div>
            <strong>{admin ? "Administrator" : `${me.data?.bank} officer`}</strong>
            <small>{me.data?.email}</small>
          </div>
          <button className="icon-button" aria-label="Sign out" onClick={signOut}>
            <LogOut size={17} />
          </button>
        </div>
      </aside>
      <main className="main-content">
          <ErrorBox
            error={me.error || overview.error || bankCases.error || actionError}
          />
          {view === "cases" && !selected && (
            <>
              <div className="page-heading">
                <h1>
                  <span>All</span> Cases
                </h1>
                <div className="filters">
                  {admin && (
                    <select
                      aria-label="Bank"
                      value={bank}
                      onChange={(e) => setBank(e.target.value)}
                    >
                      <option value="">All banks</option>
                      {BANKS.map((b) => (
                        <option key={b}>{b}</option>
                      ))}
                    </select>
                  )}
                  {runs.length > 0 && (
                    <select
                      aria-label="City run"
                      value={run}
                      onChange={(e) => setChosenRun(e.target.value)}
                    >
                      {runs.map((r) => (
                        <option key={r} value={r}>
                          Run {r}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              </div>
              <section className="stats">
                <div>
                  <i>
                    <ArrowUpRight size={18} />
                  </i>
                  <p>
                    Reported stolen
                    <strong>
                      <Money value={stolen} />
                    </strong>
                  </p>
                </div>
                <div>
                  <i>
                    <Lock size={17} />
                  </i>
                  <p>
                    Frozen
                    <strong>
                      <Money value={held} />
                    </strong>
                  </p>
                </div>
                <div className="wide">
                  <p>
                    {stolen
                      ? `${Math.floor((held / stolen) * 100)}% of the stolen money is frozen`
                      : "No theft reported"}
                  </p>
                  <HeldBar held={held} stolen={stolen} />
                </div>
              </section>
              <section className="panel">
                <div className="panel-heading">
                  <div className="tabs">
                    {[
                      ["all", "All", rows.length],
                      [
                        "open",
                        "Open",
                        rows.filter((c) => c.status === "OPEN").length,
                      ],
                      [
                        "closed",
                        "Closed",
                        rows.filter((c) => c.status !== "OPEN").length,
                      ],
                      [
                        "attention",
                        "Urgent or unsure",
                        rows.filter((c) => c.flags?.length).length,
                      ],
                    ].map(([id, label, count]) => (
                      <button
                        key={id}
                        aria-pressed={filter === id}
                        onClick={() => setFilter(String(id))}
                      >
                        {label} <span>{count}</span>
                      </button>
                    ))}
                  </div>
                  <label className="search-field">
                    <Search size={16} />
                    <input
                      aria-label="Search cases"
                      placeholder="Search"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                    />
                  </label>
                </div>
                {!cases.length ? (
                  <Empty>
                    {!loaded
                      ? "Loading…"
                      : rows.length
                        ? "No case matches."
                        : "No cases yet."}
                  </Empty>
                ) : (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Case</th>
                          <th>Bank</th>
                          <th>Message</th>
                          <th className="number">Stolen</th>
                          <th className="number">Frozen</th>
                          <th>Status</th>
                          <th />
                        </tr>
                      </thead>
                      <tbody>
                        {cases.map((c) => (
                          <tr key={c.id} onClick={() => setSelected(c.id)}>
                            <td>
                              <button
                                className="row-link"
                                aria-label={`Open case ${c.city_case_id || c.id}`}
                              >
                                {c.city_case_id || "–"}
                              </button>
                            </td>
                            <td>
                              <Bank name={c.bank} />
                            </td>
                            <td className="message">
                              {c.message || (
                                <span className="muted">
                                  Reported at another bank
                                </span>
                              )}
                            </td>
                            <td className="number">
                              {c.progress?.stolen ? (
                                <Money value={c.progress.stolen} />
                              ) : (
                                "–"
                              )}
                            </td>
                            <td className="number">
                              {c.progress?.stolen ? (
                                <Money value={c.progress.held} />
                              ) : (
                                "–"
                              )}
                            </td>
                            <td>
                              <Status value={statusOf(c)} />
                              {c.flags?.map((f) => (
                                <span
                                  key={f}
                                  className={`tag ${f === "URGENT" ? "red" : "amber"}`}
                                >
                                  {f.toLowerCase()}
                                </span>
                              ))}
                            </td>
                            <td>
                              <ChevronRight size={16} />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}
          {view === "cases" && selected && (
            <>
              <button className="text-button back" onClick={() => setSelected(null)}>
                <ArrowLeft size={15} /> Cases
              </button>
              <ErrorBox error={detail.error} />
              <div className="page-heading case-heading">
                <div>
                  <h1>
                    {current?.city_case_id
                      ? `Case ${current.city_case_id}`
                      : "Message"}
                  </h1>
                  {current && <Status value={statusOf(current)} />}
                </div>
                {current && (
                  <div className="case-facts">
                    {current.progress.stolen > 0 && (
                      <div>
                        <p>
                          <strong>
                            <Money value={current.progress.held} />
                          </strong>{" "}
                          frozen of <Money value={current.progress.stolen} />
                        </p>
                        <HeldBar
                          held={current.progress.held}
                          stolen={current.progress.stolen}
                        />
                      </div>
                    )}
                    <p>
                      AI cost
                      <strong>${current.cost.usd.toFixed(4)}</strong>
                    </p>
                  </div>
                )}
              </div>
              <Replay
                path={`${base}/cases/${selected}/replay`}
                mark={
                  admin ? undefined : `portal/cases/${selected}/corrections`
                }
              />
              {!!current?.linked_cases.length && (
                <section className="panel">
                  <div className="panel-heading">
                    <h2>Linked cases</h2>
                  </div>
                  {current.linked_cases.map((link) => (
                    <button
                      className="list-row link-row"
                      key={link.id}
                      onClick={() => setSelected(link.id)}
                    >
                      <div>
                        <strong>
                          {link.city_case_id
                            ? `Case ${link.city_case_id}`
                            : "Another message"}{" "}
                          · {link.bank}
                        </strong>
                        <small>
                          {link.same_theft
                            ? "Reports the same theft"
                            : link.release_request
                              ? `Asks for the release of money in ${link.accounts.join(", ")}`
                              : `The stolen money also went to ${link.accounts.join(", ")}`}
                        </small>
                      </div>
                      <Status value={link.status} />
                      <ChevronRight size={16} />
                    </button>
                  ))}
                </section>
              )}
              {!admin && (
                <p className="privacy">
                  You see full details for {me.data?.bank} only. For other banks
                  you see the bank and the amount, so that you can follow the
                  money. Their account numbers and customers stay private.
                </p>
              )}
            </>
          )}
          {view !== "cases" && (
            <div className="page-heading">
              <h1>{nav.find((n) => n.id === view)?.label}</h1>
            </div>
          )}
          {view === "freezes" && (
            <section className="panel">
              <ErrorBox error={freezes.error} />
              {!freezes.data?.length ? (
                <Empty>{freezes.data ? "No freezes yet." : "Loading…"}</Empty>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Account</th>
                        {admin && <th>Bank</th>}
                        <th className="number">Amount</th>
                        <th>Kind</th>
                        <th>Rule</th>
                        <th>Case</th>
                        <th>Status</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {freezes.data.map((f) => (
                        <tr
                          key={f.id}
                          onClick={() => {
                            setView("cases");
                            setSelected(f.case_uuid);
                          }}
                        >
                          <td>
                            <button className="row-link">{f.account_id}</button>
                          </td>
                          {admin && (
                            <td>
                              <Bank name={f.bank} />
                            </td>
                          )}
                          <td className="number"><Money value={f.amount} /></td>
                          <td>
                            {f.kind === "TEMPORARY" ? "Temporary" : "Permanent"}
                          </td>
                          <td>{f.basis}</td>
                          <td>
                            {f.city_case_id || "–"} · {f.run}
                          </td>
                          <td>
                            <Status value={f.status} />
                          </td>
                          <td>
                            <ChevronRight size={16} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
          {view === "banks" && (
            <section className="panel">
              <ErrorBox error={officers.error} />
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Bank</th>
                      <th className="number">Cases</th>
                      <th className="number">Open</th>
                      <th className="number">Active freezes</th>
                      <th>Portal access</th>
                    </tr>
                  </thead>
                  <tbody>
                    {BANKS.map((name) => {
                      const mine = all.filter((c) => c.bank === name),
                        staff = (officers.data || []).filter(
                          (o) => o.bank === name,
                        );
                      return (
                        <tr key={name}>
                          <td>
                            <Bank name={name} />
                          </td>
                          <td className="number">{mine.length}</td>
                          <td className="number">
                            {mine.filter((c) => c.status === "OPEN").length}
                          </td>
                          <td className="number">
                            {
                              (freezes.data || []).filter(
                                (f) => f.bank === name && f.status === "ACTIVE",
                              ).length
                            }
                          </td>
                          <td>
                            {!staff.length && (
                              <span className="muted">No account</span>
                            )}
                            {staff.map((officer) => (
                              <div className="officer" key={officer.id}>
                                <span>{officer.email}</span>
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
                                  {officer.status === "APPROVED"
                                    ? "Suspend"
                                    : "Approve"}
                                </Button>
                              </div>
                            ))}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <p className="panel-note">
                Suspending a bank only closes its portal. The system still
                handles its cases.
              </p>
            </section>
          )}
          {view === "errors" && (
            <section className="panel">
              <ErrorBox error={failures.error} />
              {!failures.data?.length ? (
                <Empty>No errors.</Empty>
              ) : (
                failures.data.map((f) => (
                  <div className="list-row" key={f.id}>
                    <div>
                      <strong>{ERROR_NAMES[f.category] || f.category}</strong>
                      <small>{errorText(f.message)}</small>
                      <small>
                        {f.run ? `Run ${f.run} · ` : ""}
                        {new Date(f.created_at).toLocaleString("en-GB", {
                          timeZone: "Asia/Dhaka",
                        })}
                      </small>
                    </div>
                  </div>
                ))
              )}
            </section>
          )}
          {view === "costs" && overview.data && (
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>${overview.data.total_cost_usd.toFixed(4)} in total</h2>
                  <p>
                    About ৳{overview.data.total_cost_bdt.toFixed(2)}, at 1 USD = ৳
                    {overview.data.usd_to_bdt.toFixed(2)} (
                    {overview.data.exchange_rate_as_of})
                    {overview.data.unpriced_calls > 0 &&
                      `. ${overview.data.unpriced_calls} calls have no price.`}
                  </p>
                </div>
              </div>
              {!overview.data.costs.length ? (
                <Empty>No AI calls yet.</Empty>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Case</th>
                        <th>Model</th>
                        <th className="number">Input tokens</th>
                        <th className="number">Output tokens</th>
                        <th className="number">USD</th>
                        <th className="number">BDT</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.data.costs
                        .map((c) => ({
                          ...c,
                          match: all.find((x) => x.id === c.case_uuid),
                        }))
                        .sort(
                          (a, b) =>
                            runNumber(b.match?.run) - runNumber(a.match?.run) ||
                            b.cost_usd - a.cost_usd,
                        )
                        .map(({ match, ...c }, i) => (
                          <tr key={i}>
                            <td>
                              {match
                                ? `${match.city_case_id || "Message"} · ${match.run}`
                                : (c.case_uuid || "–").slice(0, 8)}
                            </td>
                            <td>{c.model}</td>
                            <td className="number">
                              {(c.input_tokens || 0).toLocaleString("en-US")}
                            </td>
                            <td className="number">
                              {(c.output_tokens || 0).toLocaleString("en-US")}
                            </td>
                            <td className="number">${c.cost_usd.toFixed(5)}</td>
                            <td className="number">৳{c.cost_bdt.toFixed(3)}</td>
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
              <ErrorBox error={documents.error} />
              {documents.data?.map((doc) => (
                <details className="document" key={doc.id}>
                  <summary>
                    <BookOpen size={17} />
                    <div>
                      <strong>{doc.title}</strong>
                      <small>
                        {doc.id} · in force from {doc.effective}
                      </small>
                    </div>
                    <ChevronRight size={16} />
                  </summary>
                  <pre>
                    {doc.body ||
                      doc.extracted_text ||
                      "This document has no text."}
                  </pre>
                </details>
              ))}
            </section>
          )}
          {view === "notices" && (
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <p>
                    The system reads these before it handles the next message. A
                    notice cannot allow a freeze.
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
                  placeholder="Write a notice…"
                  aria-label="New notice"
                />
                <Button type="submit">
                  Publish
                </Button>
              </form>
              <ErrorBox error={notices.error} />
              {notices.data?.map((notice) => (
                <NoticeEditor key={notice.id} notice={notice} mutate={mutate} />
              ))}
            </section>
          )}
      </main>
    </div>
  );
}

function NoticeEditor({
  notice,
  mutate,
}: {
  notice: Notice;
  mutate: (path: string, method: string, body?: unknown) => Promise<boolean>;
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
          if (
            editing &&
            !(await mutate(`portal/notices/${notice.id}`, "PUT", { text }))
          )
            return;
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
