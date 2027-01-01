"use client";

import { useQuery } from "@tanstack/react-query";
import { APIError, api, type Case, type CaseDetailResponse, type Freeze, type Hop, type TimelineEntry } from "./api";

type BankRecords = { cases: Record<string, CaseDetailResponse>; unreadable: number };

const registeredOperations = new Set(["account", "transfer", "transfers", "attachment", "action", "close", "wait", "reply"]);

export function portalHops(hops: Hop[]): Hop[] {
  return hops.map((hop) => {
    const fromMasked = hop.from_masked ?? / · private$/.test(hop.from_account);
    const toMasked = hop.to_masked ?? / · private$/.test(hop.to_account);
    const id = hop.id.slice(-8);
    return {
      ...hop, ref: hop.ref === "masked" ? null : hop.ref,
      from_masked: fromMasked, to_masked: toMasked,
      from_account: fromMasked && !hop.from_masked ? "Private " + id + " / A" : hop.from_account,
      to_account: toMasked && !hop.to_masked ? "Private " + id + " / B" : hop.to_account,
    };
  });
}

export function caseTimeline(detail: CaseDetailResponse): TimelineEntry[] {
  return detail.timeline.map((entry) => {
    const recorded = entry.summary.toLowerCase().replace(/ recorded$/, "").replaceAll(" ", "_");
    return {
      ...entry, operation: entry.operation ?? (registeredOperations.has(recorded) ? recorded : undefined),
      status: entry.kind === "UNSURE" ? "UNCERTAIN" : entry.kind === "VALIDATION_BLOCK" ? "BLOCKED" :
        entry.kind === "ACTION_RESULT" ? "RECEIVED" : "RECORDED",
    };
  });
}

export function caseWithActivity(row: Case, detail?: CaseDetailResponse): Case {
  const timeline = detail ? caseTimeline(detail) : [];
  const latest = timeline.at(-1);
  const evidence = timeline.findLast((entry) => ["DECISION", "UNSURE", "EVIDENCE_SUFFICIENT"].includes(entry.kind));
  return {
    ...row,
    current_operation: latest?.operation || latest?.kind,
    last_activity_at: latest?.created_at || undefined,
    needs_evidence: row.status === "OPEN" && evidence?.kind === "UNSURE",
  };
}

export function useBankRecords(rows?: Case[], enabled = true, scope?: string) {
  const ids = rows?.map((row) => row.id).sort() || [];
  return useQuery<BankRecords, APIError>({
    queryKey: ["portal-bank-records", scope, ids],
    enabled: !!rows && enabled,
    staleTime: 15000,
    refetchInterval: 30000,
    retry: false,
    queryFn: async ({ signal }) => {
      const cases: Record<string, CaseDetailResponse> = {};
      let unreadable = 0;
      // The portal API exposes freeze records on authorized case responses.
      // Bound concurrent requests and retain the case identifier with each response.
      for (let offset = 0; offset < ids.length; offset += 6) {
        signal.throwIfAborted();
        await Promise.all(ids.slice(offset, offset + 6).map(async (id) => {
          try {
            cases[id] = await api<CaseDetailResponse>("portal/cases/" + encodeURIComponent(id), "GET", undefined, signal);
          } catch (error) {
            if (signal.aborted || (error instanceof APIError && [401, 403].includes(error.status))) throw error;
            unreadable += 1;
          }
        }));
      }
      return { cases, unreadable };
    },
  });
}

export function bankFreezes(records?: BankRecords): Freeze[] | undefined {
  if (!records) return undefined;
  return Object.entries(records.cases).flatMap(([caseId, data]) =>
    data.freezes.map((freeze) => ({ ...freeze, case_uuid: caseId, record_id: caseId + ":" + freeze.id })));
}
