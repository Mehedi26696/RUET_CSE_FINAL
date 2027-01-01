"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { api, useAPI } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { useQueryClient } from "@tanstack/react-query";
import type {
  Correction,
  Moment,
  Replay as ReplayData,
  ReplayHop,
} from "@/lib/api";

const SPEED = 2.5; // city minutes shown in one second
const NODE = { width: 176, height: 78 };
const time = (value: string | number) =>
  new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    timeZone: "Asia/Dhaka",
  }).format(new Date(value));
const ms = (value: string) => new Date(value).getTime();
const taka = (value: number) => `${value.toLocaleString("en-US")} BDT`;

type State =
  | "idle"
  | "stolen"
  | "passed"
  | "asked"
  | "HELD"
  | "TEMPORARY"
  | "REVIEW"
  | "RELEASED"
  | "LAPSED";
const LABEL: Record<State, string> = {
  idle: "No stolen money yet",
  stolen: "Stolen money, not frozen",
  passed: "Money passed on",
  asked: "Freeze requested",
  HELD: "Frozen",
  TEMPORARY: "Frozen for now",
  REVIEW: "Frozen, rule under review",
  RELEASED: "Released",
  LAPSED: "Freeze ended",
};
const TONE: Record<State, string> = {
  idle: "idle",
  stolen: "red",
  passed: "done",
  asked: "amber",
  HELD: "green",
  TEMPORARY: "blue",
  REVIEW: "amber",
  RELEASED: "idle",
  LAPSED: "red",
};

/** What was true about one account at one moment. */
function accountAt(data: ReplayData, account: string, now: number) {
  let state: State = "idle";
  let held = 0;
  const received = data.hops
    .filter((h) => h.to === account && ms(h.at) <= now)
    .reduce((sum, h) => sum + h.amount, 0);
  const caller = data.nodes.find((n) => n.id === account)?.caller;
  const sent = data.hops
    .filter((h) => h.from === account && ms(h.at) <= now)
    .reduce((sum, h) => sum + h.amount, 0);
  if (received && !caller) state = sent >= received ? "passed" : "stolen";
  for (const hold of data.holds.filter((h) => h.account === account)) {
    const last = hold.states.filter((s) => ms(s.at) <= now).at(-1);
    if (last) {
      state = last.state as State;
      if (!["RELEASED", "LAPSED"].includes(last.state)) held += hold.amount;
    } else if (hold.asked_at && ms(hold.asked_at) <= now && state !== "HELD")
      state = "asked";
  }
  return { state, held, received };
}

/** `mark` is where an officer sends a correction. An administrator has none. */
export function Replay({ path, mark }: { path: string; mark?: string }) {
  const query = useAPI<ReplayData>(path);
  if (query.error)
    return (
      <div className="panel empty">
        {query.error.status === 404
          ? "There is nothing to replay for this case."
          : query.error.message}
      </div>
    );
  if (!query.data) return <div className="panel empty">Loading the case…</div>;
  return <Player key={query.data.id} data={query.data} mark={mark} />;
}

function Player({ data, mark }: { data: ReplayData; mark?: string }) {
  const start = ms(data.start),
    end = ms(data.end);
  const [now, setNow] = useState(end);
  const [playing, setPlaying] = useState(false);
  const [following, setFollowing] = useState(data.live);
  const [account, setAccount] = useState<string | null>(null);
  const list = useRef<HTMLOListElement>(null);

  useEffect(() => {
    if (following) setNow(end);
  }, [following, end]);
  useEffect(() => {
    if (!playing) return;
    let frame = 0,
      before = performance.now();
    const tick = (stamp: number) => {
      const passed = stamp - before;
      before = stamp;
      setNow((value) => Math.min(end, value + passed * 60 * SPEED));
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, end]);
  useEffect(() => {
    if (playing && now >= end) setPlaying(false);
  }, [playing, now, end]);

  const jump = useCallback((value: number) => {
    setPlaying(false);
    setFollowing(false);
    setNow(value);
  }, []);
  const index = data.moments.findLastIndex((m) => ms(m.at) <= now);
  const moment = index >= 0 ? data.moments[index] : null;
  const go = useCallback(
    (step: number) => {
      const next =
        step > 0
          ? data.moments.find((m) => ms(m.at) > now)
          : data.moments.findLast((m) => ms(m.at) < now - 500);
      if (next) jump(ms(next.at));
    },
    [data.moments, now, jump],
  );
  const toggle = useCallback(() => {
    setFollowing(false);
    if (!playing && now >= end - 1000) setNow(start);
    setPlaying(!playing);
  }, [playing, now, end, start]);
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (/INPUT|TEXTAREA|SELECT|BUTTON/.test(target.tagName)) return;
      if (event.key === " ") toggle();
      else if (event.key === "ArrowRight") go(1);
      else if (event.key === "ArrowLeft") go(-1);
      else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [go, toggle]);
  useEffect(() => {
    const box = list.current,
      row = box?.querySelector<HTMLElement>("[aria-current]");
    if (box && row)
      box.scrollTop = row.offsetTop - box.clientHeight / 2 + row.clientHeight / 2;
  }, [index]);

  const place = (value: string) => ((ms(value) - start) / (end - start)) * 100;
  const states = data.nodes.map((n) => accountAt(data, n.id, now));
  const held = states.reduce((sum, s) => sum + s.held, 0);
  const minutes = Math.floor((now - ms(data.reported_at)) / 60000);

  return (
    <div className="replay">
      <div className="replay-main">
        <section className="panel">
          <div className="map-head">
            <h2>Money map</h2>
            <div className="legend">
              <span className="red">Stolen</span>
              <span className="amber">In progress</span>
              <span className="blue">Frozen for now</span>
              <span className="green">Frozen</span>
            </div>
          </div>
          <Map
            data={data}
            now={now}
            selected={account}
            onSelect={(id) => setAccount(id === account ? null : id)}
          />
          <div className="player">
            <div className="player-row">
              <button
                className="play"
                onClick={toggle}
                aria-label={playing ? "Pause" : "Play"}
              >
                {playing ? <Pause size={17} /> : <Play size={17} />}
              </button>
              <button
                className="icon-button"
                onClick={() => go(-1)}
                aria-label="Previous event"
              >
                <SkipBack size={16} />
              </button>
              <button
                className="icon-button"
                onClick={() => go(1)}
                aria-label="Next event"
              >
                <SkipForward size={16} />
              </button>
              <strong className="clock">{time(now)}</strong>
              <span className="muted">
                {minutes < 0
                  ? `${Math.abs(minutes)} min before the report`
                  : `${minutes} min after the report`}
              </span>
              {data.nodes.length > 0 && (
                <span className="held-now">{taka(held)} frozen</span>
              )}
              {data.live && (
                <button
                  className={`live ${following ? "on" : ""}`}
                  onClick={() => {
                    setPlaying(false);
                    setFollowing(true);
                  }}
                >
                  Live
                </button>
              )}
            </div>
            <div className="track">
              <input
                type="range"
                aria-label="City time"
                aria-valuetext={time(now)}
                min={start}
                max={end}
                step={1000}
                value={now}
                onChange={(e) => jump(Number(e.target.value))}
                style={
                  {
                    "--done": `${((now - start) / (end - start)) * 100}%`,
                  } as React.CSSProperties
                }
              />
              <div className="ticks" aria-hidden>
                {data.moments.map((m) => (
                  <i
                    key={m.id}
                    className={toneOf(m)}
                    style={{ left: `${place(m.at)}%` }}
                  />
                ))}
              </div>
            </div>
            <div className="track-ends">
              <span>{time(start).slice(0, 5)}</span>
              <span>City time</span>
              <span>{time(end).slice(0, 5)}</span>
            </div>
          </div>
        </section>
        {data.claim && (
          <section className="panel claim">
            <div>
              <h4>The caller says</h4>
              <p>{data.claim.says}</p>
            </div>
            <div>
              <h4>The bank record shows</h4>
              <ul>
                {data.claim.record.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </div>
          </section>
        )}
        <section className="panel">
          <div className="panel-heading">
            <h2>What happened</h2>
          </div>
          <ol className="moments" ref={list}>
            {data.moments.map((m, i) => (
              <li key={m.id}>
                <button
                  className={i > index ? "later" : ""}
                  aria-current={i === index || undefined}
                  onClick={() => {
                    setAccount(null);
                    jump(ms(m.at));
                  }}
                >
                  <time>{time(m.at).slice(0, 5)}</time>
                  <i className={toneOf(m)} />
                  <span>
                    <strong>
                      {m.title}
                      {m.unsure && <em className="tag amber">Unsure</em>}
                      {!!m.corrections?.length && (
                        <em className="tag violet">Used a correction</em>
                      )}
                      {data.marked_wrong.some((c) => c.step === m.id) && (
                        <em className="tag red">Marked wrong</em>
                      )}
                    </strong>
                    {m.text && <small>{m.text}</small>}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </section>
      </div>
      <aside className="panel envelope">
        {account ? (
          <AccountView
            data={data}
            account={account}
            now={now}
            close={() => setAccount(null)}
            jump={jump}
          />
        ) : (
          <MomentView
            key={moment?.id}
            moment={moment}
            mark={mark}
            marked={data.marked_wrong.filter((c) => c.step === moment?.id)}
          />
        )}
        <Knowledge data={data} now={now} used={account ? [] : moment?.used} />
        <Rules data={data} now={now} account={account} />
      </aside>
    </div>
  );
}

function toneOf(m: Moment) {
  if (m.kind === "RULE_CHANGE") return "violet";
  if (m.kind === "VALIDATION_BLOCK" || m.ok === false) return "amber";
  if (["REQUEST_FREEZE", "CONFIRM_FREEZE"].includes(m.kind)) return "green";
  if (m.kind === "REPORT") return "red";
  if (["DECISION", "UNSURE"].includes(m.kind)) return "blue";
  return "idle";
}

function Map({
  data,
  now,
  selected,
  onSelect,
}: {
  data: ReplayData;
  now: number;
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const layout = useMemo(() => {
    const columns: string[][] = [];
    for (const node of data.nodes) (columns[node.depth] ??= []).push(node.id);
    const filled = columns.filter(Boolean);
    const tallest = Math.max(1, ...filled.map((c) => c.length));
    const width = Math.max(820, filled.length * 290),
      height = Math.max(230, tallest * 112 + 30);
    const places: Record<string, { x: number; y: number }> = {};
    filled.forEach((column, c) =>
      column.forEach((id, r) => {
        const gap = (width - 40 - NODE.width) / Math.max(1, filled.length - 1);
        places[id] = {
          x: filled.length === 1 ? (width - NODE.width) / 2 : 20 + c * gap,
          y: (height / (column.length + 1)) * (r + 1) - NODE.height / 2,
        };
      }),
    );
    return { places, width, height };
  }, [data.nodes]);
  if (!data.nodes.length)
    return <div className="empty">No money moved in this case.</div>;
  return (
    <div className="map">
      <svg
        viewBox={`0 0 ${layout.width} ${layout.height}`}
        role="group"
        aria-label="Path of the money"
      >
        {data.hops.map((hop) => (
          <Edge
            key={hop.id}
            hop={hop}
            from={layout.places[hop.from]}
            to={layout.places[hop.to]}
            now={now}
            tone={TONE[accountAt(data, hop.to, now).state]}
          />
        ))}
        {data.nodes.map((node) => {
          const { x, y } = layout.places[node.id];
          const { state, held, received } = accountAt(data, node.id, now);
          const cash = node.bank === "CASH";
          const label = node.caller
            ? state === "idle"
              ? "The caller"
              : LABEL[state]
            : data.claim && state === "idle"
              ? "The sender"
              : cash
              ? received
                ? "Withdrawn, cannot be frozen"
                : "Not withdrawn yet"
              : LABEL[state];
          return (
            <g
              key={node.id}
              className={`node ${TONE[state]} ${selected === node.id ? "selected" : ""}`}
              transform={`translate(${x} ${y})`}
              role="button"
              tabIndex={0}
              aria-label={`${node.id}: ${label}`}
              onClick={() => onSelect(node.id)}
              onKeyDown={(e) => {
                if (e.key !== "Enter") return;
                onSelect(node.id);
              }}
            >
              <rect width={NODE.width} height={NODE.height} rx={10} />
              <rect className="stripe" width={4} height={NODE.height - 24} x={0} y={12} rx={2} />
              <text className="node-bank" x={16} y={22}>
                {cash ? "ATM" : node.bank}
                {node.type ? ` · ${node.type.replaceAll("_", " ").toLowerCase()}` : ""}
              </text>
              <text className="node-id" x={16} y={43}>
                {node.id}
              </text>
              <text className="node-state" x={16} y={63}>
                {held ? `${taka(held)} ${state === "TEMPORARY" ? "frozen for now" : state === "REVIEW" ? "under review" : "frozen"}` : label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function Edge({
  hop,
  from,
  to,
  now,
  tone,
}: {
  hop: ReplayHop;
  from: { x: number; y: number };
  to: { x: number; y: number };
  now: number;
  tone: string;
}) {
  const happened = ms(hop.at) <= now,
    known = ms(hop.known_at) <= now;
  const back = to.x <= from.x;
  const x1 = from.x + (back ? 0 : NODE.width),
    x2 = to.x + (back ? NODE.width : 0) - (back ? -8 : 8),
    y1 = from.y + NODE.height / 2,
    y2 = to.y + NODE.height / 2;
  const middle = (x1 + x2) / 2;
  const line = `M${x1} ${y1} C${middle} ${y1} ${middle} ${y2} ${x2} ${y2}`;
  const color = !happened ? "idle" : tone === "idle" ? "done" : tone;
  return (
    <g className={`edge ${color} ${happened ? "" : "future"} ${known ? "" : "unknown"}`}>
      <path d={line} />
      <path
        className="head"
        d={back ? `M${x2} ${y2 - 5} l-8 5 l8 5 z` : `M${x2} ${y2 - 5} l8 5 l-8 5 z`}
      />
      {happened && tone === "red" && (
        <circle r={4.5}>
          <animateMotion dur="1.6s" repeatCount="indefinite" path={line} />
        </circle>
      )}
      <text x={middle} y={(y1 + y2) / 2 - 9} textAnchor="middle">
        {hop.amount.toLocaleString("en-US")}
      </text>
      {happened && !known && (
        <text className="hint" x={middle} y={(y1 + y2) / 2 + 17} textAnchor="middle">
          not reported yet
        </text>
      )}
    </g>
  );
}

function MomentView({
  moment: m,
  mark,
  marked,
}: {
  moment: Moment | null;
  mark?: string;
  marked: Correction[];
}) {
  if (!m)
    return (
      <section>
        <h3>Before the report</h3>
        <p>The bank had not been told about anything yet.</p>
      </section>
    );
  return (
    <section>
      <time>{time(m.at)}</time>
      <h3>{m.title}</h3>
      {m.text && <p>{m.text}</p>}
      {m.rule_change && <RuleChange change={m.rule_change} />}
      {m.verdicts?.map((v) => (
        <div className="verdict" key={v.account}>
          <b>{v.account}</b>
          <span className={`tag ${v.verdict === "SUSPECT" ? "red" : ""}`}>
            {v.verdict.replaceAll("_", " ").toLowerCase()}
          </span>
          {v.reason && <p>{v.reason}</p>}
        </div>
      ))}
      {m.missing && (
        <p className="note">
          <b>Not sure:</b> {m.missing}
        </p>
      )}
      {m.reason && (
        <p className="note">
          <b>Reason:</b> {m.reason.replaceAll("_", " ").toLowerCase()}
        </p>
      )}
      {m.message && <blockquote>{m.message}</blockquote>}
      {m.corrections?.map((c) => (
        <div className="correction" key={c.id}>
          <b>Used a {c.bank} officer’s correction</b>
          <p>{c.text}</p>
          {c.case && <small>From case {c.case}</small>}
        </div>
      ))}
      {!!m.basis?.length && (
        <p>
          <b>Rule used:</b> {m.basis.join(", ")}
        </p>
      )}
      {marked.map((c) => (
        <div className="correction red" key={c.id}>
          <b>Marked as wrong by a {c.bank} officer</b>
          <p>{c.text}</p>
        </div>
      ))}
      {mark && (DECISIONS.includes(m.kind) || !!m.basis?.length) && (
        <MarkWrong path={mark} step={m.id} />
      )}
    </section>
  );
}

function RuleChange({
  change,
}: {
  change: NonNullable<Moment["rule_change"]>;
}) {
  const before = change.before?.text || [],
    after = change.after.text;
  return (
    <>
      {(before.length > 0 || after.length > 0) && (
        <ul className="diff">
          {before
            .filter((line) => !after.includes(line))
            .map((line) => (
              <li className="removed" key={`-${line}`}>
                <span>Before</span> {line}
              </li>
            ))}
          {after
            .filter((line) => !before.includes(line))
            .map((line) => (
              <li className="added" key={`+${line}`}>
                <span>New</span> {line}
              </li>
            ))}
          {after
            .filter((line) => before.includes(line))
            .map((line) => (
              <li key={line}>
                <span>Same</span> {line}
              </li>
            ))}
        </ul>
      )}
      <p>
        <b>Earlier freezes that had to be confirmed again:</b>{" "}
        {!change.affected.length && "none in this case"}
      </p>
      {change.affected.map((a) => (
        <p key={a.account}>
          {taka(a.amount)} in {a.account}:{" "}
          {a.confirmed_at
            ? `confirmed at ${time(a.confirmed_at)}`
            : "not confirmed"}
        </p>
      ))}
    </>
  );
}

const DECISIONS = ["DECISION", "UNSURE", "PLAN", "REPLY", "CLOSED", "LINKED"];

function MarkWrong({ path, step }: { path: string; step: string }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  if (!open)
    return (
      <Button variant="outline" className="mark" onClick={() => setOpen(true)}>
        Mark as wrong
      </Button>
    );
  return (
    <form
      className="mark"
      onSubmit={async (event) => {
        event.preventDefault();
        const explanation = new FormData(event.currentTarget).get("why");
        setBusy(true);
        setError("");
        try {
          await api(path, "POST", { explanation, tags: [`step:${step}`] });
          await client.invalidateQueries();
          setOpen(false);
        } catch (e) {
          setError(e instanceof Error ? e.message : "It was not saved");
        } finally {
          setBusy(false);
        }
      }}
    >
      <label htmlFor="why">
        <b>Why is it wrong?</b>
      </label>
      <textarea id="why" name="why" required minLength={8} maxLength={4000} autoFocus />
      <p className="muted">The system uses this in later, similar cases.</p>
      {error && <p className="note">{error}</p>}
      <div>
        <Button type="submit" disabled={busy}>
          Save
        </Button>
        <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function AccountView({
  data,
  account,
  now,
  close,
  jump,
}: {
  data: ReplayData;
  account: string;
  now: number;
  close: () => void;
  jump: (value: number) => void;
}) {
  const { state } = accountAt(data, account, now);
  const node = data.nodes.find((n) => n.id === account);
  const requests = data.moments.filter(
    (m) => m.kind === "REQUEST_FREEZE" && m.account === account,
  );
  const first = requests.find((m) => m.ok) || requests[0];
  const missing = first
    ? data.evidence.filter(
        (e) => first.used?.includes(e.id) && ms(e.known_at) > now,
      )
    : [];
  const asked = first?.asked_at ? ms(first.asked_at) : null;
  const judged = data.moments
    .filter((m) => ms(m.at) <= now)
    .flatMap((m) => m.verdicts || [])
    .filter((v) => v.account === account)
    .at(-1);
  const arrived = data.hops.some((h) => h.to === account && ms(h.at) <= now);
  let why = "";
  if (node?.bank === "CASH")
    why = arrived
      ? "This money was taken out as cash. A bank cannot freeze cash."
      : "";
  else if (["stolen", "idle"].includes(state) && !node?.caller) {
    if (now < ms(data.reported_at))
      why = "Nobody had reported the theft yet, so the system could not act.";
    else if (!first)
      why = judged
        ? `No freeze was requested. The account was judged ${judged.verdict.replaceAll("_", " ").toLowerCase()}.`
        : "No freeze was requested for this account.";
    else if (missing.length)
      why = `The freeze used ${first.basis?.join(", ")}. This was still missing:`;
    else if (asked && now < asked) why = "The system was preparing the request.";
  } else if (state === "passed")
    why = "The money had already moved on, so there was nothing here to freeze.";
  else if (state === "asked")
    why = "The request was sent. The bank had not answered yet.";
  const history = data.holds
    .filter((h) => h.account === account)
    .flatMap((h) => h.states);
  return (
    <section>
      <div className="section-head">
        <time>{time(now)}</time>
        <button className="text-button" onClick={close}>
          Back to events
        </button>
      </div>
      <h3>{account}</h3>
      <p>
        <span className={`tag ${TONE[state]}`}>
          {state === "idle" && (node?.caller || data.claim)
            ? node?.caller
              ? "The caller"
              : "The sender"
            : node?.bank === "CASH"
              ? arrived
                ? "Withdrawn"
                : "Not withdrawn yet"
              : LABEL[state]}
        </span>
      </p>
      {why && <p>{why}</p>}
      {missing.map((e) => (
        <p className="note" key={e.id}>
          <b>{e.kind}</b> {e.id}, arrived at {time(e.known_at)}
        </p>
      ))}
      {judged?.reason && (
        <p>
          <b>Why it was judged {judged.verdict.replaceAll("_", " ").toLowerCase()}:</b>{" "}
          {judged.reason}
        </p>
      )}
      {history.length > 0 && (
        <ul className="history">
          {history.map((s) => (
            <li key={s.at + s.note} className={ms(s.at) > now ? "later" : ""}>
              <button onClick={() => jump(ms(s.at))}>
                <time>{time(s.at).slice(0, 5)}</time>
                <i className={TONE[s.state as State]} />
                {s.note}
                {s.basis && !s.note.includes(s.basis) ? ` under ${s.basis}` : ""}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Knowledge({
  data,
  now,
  used = [],
}: {
  data: ReplayData;
  now: number;
  used?: string[];
}) {
  const known = data.evidence.filter((e) => ms(e.known_at) <= now),
    later = data.evidence.filter((e) => ms(e.known_at) > now);
  const row = (e: ReplayData["evidence"][number]) => (
    <li key={e.id}>
      <time>{time(e.known_at).slice(0, 5)}</time>
      <span>
        <b>{e.kind}</b> {e.id}
        {used.includes(e.id) && <em>used</em>}
        {e.text && <small>{e.text}</small>}
      </span>
    </li>
  );
  return (
    <>
      <section>
        <h4>
          Known at {time(now).slice(0, 5)} <span>{known.length}</span>
        </h4>
        {known.length ? (
          <ul className="evidence">{known.map(row)}</ul>
        ) : (
          <p className="muted">Nothing yet.</p>
        )}
      </section>
      {later.length > 0 && (
        <section>
          <h4>
            Learned later <span>{later.length}</span>
          </h4>
          <ul className="evidence later">{later.map(row)}</ul>
        </section>
      )}
    </>
  );
}

function Rules({
  data,
  now,
  account,
}: {
  data: ReplayData;
  now: number;
  account: string | null;
}) {
  const bank = data.nodes.find((n) => n.id === account)?.bank;
  const active = data.rules.filter(
    (r) =>
      (!account || r.bank === bank) &&
      ms(r.from) <= now + 60000 &&
      (!r.until || ms(r.until) > now),
  );
  if (!active.length) return null;
  return (
    <section>
      <h4>Freeze rules in force</h4>
      {active.map((r) => (
        <details className="rule" key={r.id} open={!!account}>
          <summary>
            <b>{r.id}</b> {r.bank}
            {r.changed_tonight && <em>new since {time(r.from).slice(0, 5)}</em>}
          </summary>
          <small>{r.title}</small>
          <ul>
            {r.text.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </details>
      ))}
    </section>
  );
}
