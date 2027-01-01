"use client";

import { useQuery } from "@tanstack/react-query";

export class APIError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, method = "GET", body?: unknown, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api/" + path, {
      method, signal, credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new APIError(502, "Connection lost. Check the service and try again.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const validation = Array.isArray(data?.detail) ? data.detail[0]?.msg : undefined;
    throw new APIError(response.status, typeof data?.detail === "string" ? data.detail : validation || "Request failed.");
  }
  return data;
}

export function useAPI<T>(path: string, enabled = true, interval: number | false = 5000) {
  return useQuery<T, APIError>({
    queryKey: [path], queryFn: ({ signal }) => api<T>(path, "GET", undefined, signal),
    enabled, refetchInterval: interval, retry: false, staleTime: 2500,
  });
}

export type User = {
  id: string; email: string; role: "ADMIN" | "OFFICER"; bank: string | null;
  status: string; created_at?: string;
};

export type Case = Exchange & {
  id: string; city_case_id: string | null; run_uuid?: string; bank: string; status: string;
  created_at: string; last_activity_at?: string; current_operation?: string | null; needs_evidence?: boolean;
  estimated_cost_usd?: number | null; estimated_cost_bdt?: number | null; cost_incomplete?: boolean;
};

export type Hop = {
  id: string; from_account: string; from_bank: string; from_masked?: boolean;
  to_account: string; to_bank: string; to_masked?: boolean;
  amount: number; ref: string | null; at?: string; is_origin?: boolean; status?: string;
};

export type TimelineEntry = {
  id: string; kind: string; summary: string; created_at: string | null; city_at?: string;
  operation?: string | null; status: string; result_status?: string; action_type?: string;
  correction_influenced?: boolean; evidence_sufficient?: boolean | null;
  evidence_gap?: boolean; policy?: string; evidence?: string[]; reason?: string;
  reasons?: string[]; basis?: string[]; uncertain?: string | null;
  result?: string | null; message_to_caller?: string | null;
};

export type Account = { account_id: string; bank: string; type?: string; balance?: number };
export type Freeze = {
  id: string; record_id?: string; case_uuid: string; run_uuid?: string; bank?: string;
  account_id: string; amount: number; kind: string; status: string; basis?: string;
  expires_at?: string | null; created_at?: string; history?: { id: string; operation: string; status: string; at: string }[];
};
export type Correction = { id: string; explanation: string; created_at: string };

export type CaseDetail = Case & {
  timeline: TimelineEntry[]; hops: Hop[]; linked_cases: string[];
  accounts: Account[]; freezes: Freeze[]; corrections: Correction[];
  message?: string | null;
  progress?: { stolen: number; held: number; guarding_freeze: boolean };
};

export type CaseDetailResponse = Pick<CaseDetail,
  "id" | "status" | "hops" | "accounts" | "linked_cases" | "message" | "progress"
> & {
  city_case_id?: string | null;
  timeline: Omit<TimelineEntry, "status">[];
  freezes: Pick<Freeze, "id" | "account_id" | "amount" | "kind" | "status" | "basis">[];
};

export type Exchange = { usd_to_bdt?: number; exchange_rate_as_of?: string };
export type Run = { id: string; city_run_id: string; status: string; last_event_n: number; created_at?: string };
export type Usage = {
  case_uuid?: string; model: string; cost_usd: number | null; cost_bdt: number | null;
  input_tokens: number; output_tokens: number; unpriced_calls?: number;
};
export type Overview = Exchange & {
  runs: Run[]; cases: Case[]; frozen_amount: number; total_cost_usd: number;
  total_cost_bdt: number; unpriced_calls: number; costs: Usage[];
};
export type Failure = { id: string; run_uuid: string | null; category: string; message: string; created_at: string };
export type RunEvent = {
  id: string; n: number; kind: string; status: string; error: string | null;
};
export type RunDetail = Exchange & {
  run_uuid: string; status: string; last_event_n: number; queue_depth: number;
  clock: { starts_at?: string; ends_at?: string; seconds_per_minute?: number };
  events: RunEvent[]; freezes: Pick<Freeze, "id" | "status" | "kind" | "expires_at">[];
  errors: { category: string; message: string }[]; spend: Usage[];
};
export type Notice = { id: string; text: string; created_at: string };
export type BankDocument = {
  id: string; title: string; issuer: string; effective: string; body: string | null;
  extracted_text?: string; supersedes?: string | string[];
};
