"use client";

import { useMemo } from "react";
import { Background, BaseEdge, EdgeLabelRenderer, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, getBezierPath, useReactFlow, type Edge, type EdgeProps, type Node, type NodeProps } from "@xyflow/react";
import { Banknote, Crosshair, Landmark, LockKeyhole, Maximize, Minus, Plus, ScanLine, Snowflake } from "lucide-react";
import "@xyflow/react/dist/style.css";
import type { Account, Freeze, Hop } from "@/lib/api";
import { bdt, label } from "@/lib/format";
import { Empty } from "./workspace/ui";

export type MapAccount = {
  id: string; account: string; bank: string; masked: boolean; origin: boolean; cash: boolean;
  incoming: number | null; observed?: Account; freezes: Freeze[];
};

type AccountNode = Node<MapAccount & { onSelect?: (id: string) => void }, "account">;
type TransferEdge = Edge<{ hop: Hop; lane: number; onSelect: (hop: Hop) => void }, "transfer">;

function AccountTile({ data, selected }: NodeProps<AccountNode>) {
  const frozen = data.freezes.some((freeze) => freeze.status === "ACTIVE");
  const Icon = frozen ? Snowflake : data.cash ? Banknote : data.masked ? LockKeyhole : Landmark;
  const state = frozen ? "frozen" : data.origin ? "origin" : data.masked ? "masked" : "observed";
  return <div className={"account-tile " + state + (selected ? " selected" : "")}>
    <Handle type="target" position={Position.Left} isConnectable={false} />
    <button type="button" className="node-inspect nodrag nopan" onClick={(event) => { event.stopPropagation(); data.onSelect?.(data.id); }}
      aria-label={"Inspect " + data.bank + " " + data.account}>
      <span className="node-bank"><Icon size={15} /><span>{data.cash ? "Cash movement" : data.bank}</span></span>
      <strong title={data.account}>{data.account}</strong>
      <small>{frozen ? "Active freeze" : data.origin ? "Origin account" : data.masked ? "Private account" : data.observed?.type ? label(data.observed.type) : "Traced account"}</small>
      {data.incoming !== null && <span className="node-amount">{bdt(data.incoming)} <span>received</span></span>}
    </button>
    <Handle type="source" position={Position.Right} isConnectable={false} />
  </div>;
}

function TransferLine({ id, source, target, sourceX, sourceY, sourcePosition, targetX, targetY, targetPosition, markerEnd, selected, data }: EdgeProps<TransferEdge>) {
  if (!data) return null;
  const offset = data.lane * 21;
  const [path, x, y] = source === target
    ? ["M " + sourceX + " " + sourceY + " C " + (sourceX + 78 + offset) + " " + (sourceY - 145) + ", " +
      (targetX - 78 - offset) + " " + (targetY - 145) + ", " + targetX + " " + targetY, (sourceX + targetX) / 2, sourceY - 105 - offset]
    : getBezierPath({ sourceX, sourceY: sourceY + offset, sourcePosition, targetX, targetY: targetY + offset, targetPosition });
  const highlighted = selected || data.hop.is_origin;
  return <>
    <BaseEdge id={id} path={path} markerEnd={markerEnd} style={{ stroke: highlighted ? "#537a69" : "#a5aaa4", strokeWidth: selected ? 2.6 : highlighted ? 1.8 : 1.25 }} />
    <EdgeLabelRenderer><button className={"edge-label nodrag nopan" + (selected ? " selected" : "")}
      style={{ transform: "translate(-50%, -50%) translate(" + x + "px, " + y + "px)" }}
      onClick={() => data.onSelect(data.hop)} aria-label={"Inspect " + (data.hop.ref || "masked transaction") + ", " + bdt(data.hop.amount)}>
      {bdt(data.hop.amount)}
    </button></EdgeLabelRenderer>
  </>;
}

const nodeTypes = { account: AccountTile };
const edgeTypes = { transfer: TransferLine };
const defaultViewport = { x: 28, y: 42, zoom: 0.85 };
const fitOptions = { padding: 0.22, maxZoom: 1.08, minZoom: 0.12 };

function endpoint(hop: Hop, source: boolean) {
  const bank = source ? hop.from_bank : hop.to_bank;
  const account = source ? hop.from_account : hop.to_account;
  const masked = source ? hop.from_masked : hop.to_masked;
  const cash = bank === "CASH";
  const ambiguous = !masked && /private$/i.test(account);
  return { id: cash || ambiguous ? hop.id + (source ? ":source" : ":target") : bank + ":" + account, account, bank, masked: !!masked || ambiguous, cash };
}

function graphData(hops: Hop[], accounts: Account[], freezes: Freeze[]) {
  const items = new Map<string, MapAccount>();
  const observed = new Map(accounts.map((account) => [account.bank + ":" + account.account_id, account]));
  const outgoing = new Map<string, string[]>();
  const destinations = new Set<string>();
  const transfers = hops.map((hop) => {
    const from = endpoint(hop, true);
    const to = endpoint(hop, false);
    for (const item of [from, to]) {
      if (!items.has(item.id)) items.set(item.id, {
        ...item, origin: false, incoming: null, observed: observed.get(item.id),
        freezes: freezes.filter((freeze) => !item.masked && freeze.account_id === item.account && freeze.bank === item.bank),
      });
    }
    const source = items.get(from.id)!;
    const target = items.get(to.id)!;
    source.origin ||= !!hop.is_origin && !source.cash;
    target.incoming = (target.incoming ?? 0) + hop.amount;
    outgoing.set(from.id, [...(outgoing.get(from.id) || []), to.id]);
    destinations.add(to.id);
    return { hop, from: from.id, to: to.id };
  });
  for (const account of accounts) {
    const id = account.bank + ":" + account.account_id;
    if (!items.has(id)) items.set(id, {
      id, account: account.account_id, bank: account.bank, masked: false, cash: false, origin: false,
      observed: account, incoming: null, freezes: freezes.filter((freeze) => freeze.account_id === account.account_id && freeze.bank === account.bank),
    });
  }
  for (const freeze of freezes) {
    if (!freeze.bank) continue;
    const id = freeze.bank + ":" + freeze.account_id;
    if (!items.has(id)) items.set(id, {
      id, account: freeze.account_id, bank: freeze.bank, masked: false, cash: false, origin: false,
      incoming: null, freezes: freezes.filter((item) => item.account_id === freeze.account_id && item.bank === freeze.bank),
    });
  }
  const columns = new Map<string, number>();
  const roots = [...items.values()].filter((item) => item.origin || !destinations.has(item.id));
  function visit(seeds: string[]) {
    const queue = seeds.filter((id) => !columns.has(id));
    queue.forEach((id) => columns.set(id, 0));
    for (const from of queue) {
      for (const to of outgoing.get(from) || []) {
        if (columns.has(to)) continue;
        columns.set(to, columns.get(from)! + 1);
        queue.push(to);
      }
    }
  }
  visit(roots.map((item) => item.id));
  for (const id of items.keys()) if (!columns.has(id)) visit([id]);
  const rows = new Map<number, number>();
  const nodes: AccountNode[] = [...items.values()].map((data) => {
    const column = columns.get(data.id) || 0;
    const row = rows.get(column) || 0;
    rows.set(column, row + 1);
    return { id: data.id, type: "account", position: { x: column * 300, y: row * 178 }, data, ariaLabel: data.bank + " " + data.account };
  });
  const groups = new Map<string, number>();
  for (const { from, to } of transfers) {
    const key = JSON.stringify([from, to]);
    groups.set(key, (groups.get(key) || 0) + 1);
  }
  const index = new Map<string, number>();
  return { nodes, transfers: transfers.map((transfer) => {
    const key = JSON.stringify([transfer.from, transfer.to]);
    const count = index.get(key) || 0;
    index.set(key, count + 1);
    return { ...transfer, lane: count - ((groups.get(key) || 1) - 1) / 2 };
  }) };
}

function MapControls() {
  const flow = useReactFlow();
  return <div className="map-controls" aria-label="Graph controls">
    <button className="icon-button" type="button" aria-label="Zoom in" title="Zoom in" onClick={() => void flow.zoomIn()}><Plus size={17} /></button>
    <button className="icon-button" type="button" aria-label="Zoom out" title="Zoom out" onClick={() => void flow.zoomOut()}><Minus size={17} /></button>
    <button className="icon-button" type="button" aria-label="Fit to view" title="Fit to view" onClick={() => void flow.fitView(fitOptions)}><Maximize size={16} /></button>
    <button className="icon-button" type="button" aria-label="Reset view" title="Reset view" onClick={() => void flow.setViewport(defaultViewport)}><Crosshair size={17} /></button>
  </div>;
}

export function MoneyMap({ hops, accounts, freezes, selected, onAccount, onTransfer }: {
  hops: Hop[]; accounts: Account[]; freezes: Freeze[]; selected?: string;
  onAccount: (id: string) => void; onTransfer: (hop: Hop) => void;
}) {
  const graph = useMemo(() => graphData(hops, accounts, freezes), [hops, accounts, freezes]);
  const nodes = graph.nodes.map((node) => ({ ...node, data: { ...node.data, onSelect: onAccount }, selected: selected === node.id }));
  const edges: TransferEdge[] = graph.transfers.map(({ hop, from, to, lane }) => ({
    id: hop.id, source: from, target: to, selected: selected === hop.id, type: "transfer",
    ariaLabel: "Transaction " + (hop.ref || "masked") + ", " + bdt(hop.amount),
    markerEnd: { type: MarkerType.ArrowClosed, color: selected === hop.id || hop.is_origin ? "#537a69" : "#a5aaa4" },
    data: { hop, lane, onSelect: onTransfer },
  }));
  return <div className="map-layout">
    <div className="money-map">
      {nodes.length ? <ReactFlowProvider><ReactFlow<AccountNode, TransferEdge>
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
        fitView fitViewOptions={fitOptions} defaultViewport={defaultViewport} minZoom={0.12}
        nodesDraggable={false} nodesConnectable={false} nodesFocusable={false} edgesFocusable={false} noDragClassName="nodrag"
        onNodeClick={(_, node) => onAccount(node.id)}
        onEdgeClick={(_, edge) => { if (edge.data) onTransfer(edge.data.hop); }}
        onNodeDoubleClick={(_, node) => onAccount(node.id)}
      ><Background gap={19} size={1} color="#d9dcd6" /><MapControls /></ReactFlow></ReactFlowProvider>
        : <div className="graph-empty"><ScanLine size={44} strokeWidth={1} aria-hidden /><Empty title="No money movement recorded"
          description="Account lookups and traced transfers will appear here as evidence is collected." /></div>}
    </div>
    <div className="graph-legend">{hops.some((hop) => hop.is_origin) && <span><i className="origin" />Origin</span>}<span><i />Traced account</span>
      <span><Snowflake size={13} />Active freeze</span><span title="ByteCity does not provide identifiers to link private accounts across transfers"><i className="private" />Private endpoint</span></div>
  </div>;
}

export function findMapAccount(id: string, hops: Hop[], accounts: Account[], freezes: Freeze[]) {
  return graphData(hops, accounts, freezes).nodes.find((node) => node.id === id)?.data;
}
