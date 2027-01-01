"use client";
import { ReactFlow, Background, Controls, MarkerType } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { Hop } from "@/lib/api";
export function MoneyMap({ hops }: { hops: Hop[] }) {
  const accounts = [
    ...new Set(hops.flatMap((h) => [h.from_account, h.to_account])),
  ];
  const nodes = accounts.map((account, index) => ({
    id: account,
    position: { x: index * 230, y: (index % 2) * 100 + 50 },
    data: { label: account },
    style: {
      border: "1px solid #d8e0e5",
      padding: 16,
      borderRadius: 10,
      fontSize: 12,
      color: "#173a38",
      background: "white",
    },
  }));
  const edges = hops.map((h) => ({
    id: h.id,
    source: h.from_account,
    target: h.to_account,
    label: `৳ ${h.amount.toLocaleString()}${h.status === "ACTIVE" ? " · frozen" : ""}`,
    markerEnd: { type: MarkerType.ArrowClosed },
    style: { stroke: "#138a73", strokeWidth: 2 },
  }));
  if (!hops.length)
    return (
      <div className="empty">
        Traced transfers will appear here as the investigation progresses.
      </div>
    );
  return (
    <div className="money-map">
      <ReactFlow nodes={nodes} edges={edges} fitView>
        <Background gap={20} color="#dce5e5" />
        <Controls />
      </ReactFlow>
    </div>
  );
}
