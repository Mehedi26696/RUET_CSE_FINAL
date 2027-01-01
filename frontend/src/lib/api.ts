"use client";
import { useQuery } from "@tanstack/react-query";
export class APIError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  let response: Response, data;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    data = await response.json();
  } catch {
    throw new Error("Can't reach the server. Trying again.");
  }
  if (!response.ok)
    throw new APIError(
      response.status,
      typeof data.detail === "string" ? data.detail : "Request failed",
    );
  return data;
}
export function useAPI<T>(path: string, enabled = true) {
  return useQuery<T, APIError>({
    queryKey: [path],
    queryFn: () => api<T>(path),
    enabled,
    refetchInterval: 5000,
    // A page reload or a short network break is not an error worth showing.
    retry: (count, error) => !(error instanceof APIError) && count < 3,
    retryDelay: 800,
  });
}
export type User = {
  id: string;
  email: string;
  role: "ADMIN" | "OFFICER";
  bank: string | null;
  status: string;
};
export type Case = {
  id: string;
  city_case_id: string | null;
  bank: string;
  status: string;
  created_at?: string;
  estimated_cost_usd?: number;
  estimated_cost_bdt?: number;
  usd_to_bdt?: number;
  exchange_rate_as_of?: string;
  cost_incomplete?: boolean;
  message?: string | null;
  run?: string | null;
  flags?: ("URGENT" | "UNSURE")[];
  progress?: { stolen: number; held: number; guarding_freeze: boolean };
};
export type Hop = {
  id: string;
  from_account: string;
  from_bank: string;
  to_account: string;
  to_bank: string;
  amount: number;
  ref: string;
  status?: string;
};
export type CaseDetail = {
  id: string;
  city_case_id: string | null;
  status: string;
  message: string | null;
  progress: { stolen: number; held: number; guarding_freeze: boolean };
  timeline: {
    id: string;
    kind: string;
    summary: string;
    operation: string | null;
    reasons: string[];
    evidence: string[];
    basis: string[];
    uncertain: string | null;
    result: string | null;
    message_to_caller: string | null;
    created_at: string;
    correction_influenced?: boolean;
  }[];
  hops: Hop[];
  linked_cases: {
    id: string;
    city_case_id: string | null;
    bank: string;
    status: string;
    accounts: string[];
    same_theft: boolean;
    release_request: boolean;
  }[];
  cost: { usd: number; bdt: number };
  accounts: {
    account_id: string;
    type: string;
    balance?: number;
    owner?: string;
  }[];
  freezes: {
    id: string;
    account_id: string;
    amount: number;
    kind: string;
    status: string;
    basis: string;
  }[];
};
export type Overview = {
  runs: {
    id: string;
    city_run_id: string;
    status: string;
    last_event_n: number;
  }[];
  cases: Case[];
  frozen_amount: number;
  total_cost_usd: number;
  total_cost_bdt: number;
  usd_to_bdt: number;
  exchange_rate_as_of: string;
  unpriced_calls: number;
  costs: {
    case_uuid: string;
    model: string;
    cost_usd: number;
    cost_bdt: number;
    input_tokens: number;
    output_tokens: number;
  }[];
};
export type Failure = {
  id: string;
  category: string;
  run?: string | null;
  message: string;
  created_at: string;
};
export type Freeze = {
  id: string;
  freeze_id: string;
  account_id: string;
  bank: string;
  amount: number;
  kind: string;
  status: string;
  basis: string;
  case_uuid: string;
  city_case_id: string | null;
  run: string;
};
export type Notice = { id: string; text: string };
export type BankDocument = {
  id: string;
  title: string;
  issuer: string;
  effective: string;
  body: string | null;
  extracted_text?: string;
};
export type Correction = {
  id: string;
  bank: string;
  text: string;
  case: string | null;
  step: string | null;
};
export type Moment = {
  id: string;
  at: string;
  asked_at?: string;
  kind: string;
  title: string;
  text: string;
  account?: string | null;
  verdicts?: { account: string; verdict: string; reason: string }[];
  used?: string[];
  basis?: string[];
  missing?: string;
  unsure?: boolean;
  message?: string;
  reason?: string;
  corrections?: Correction[];
  ok?: boolean;
  rule_change?: {
    before: { id: string; text: string[] } | null;
    after: { id: string; text: string[] };
    affected: { account: string; amount: number; confirmed_at: string | null }[];
  };
};
export type ReplayHop = {
  id: string;
  from: string;
  to: string;
  amount: number;
  at: string;
  known_at: string;
  ref: string | null;
};
export type Replay = {
  id: string;
  live: boolean;
  start: string;
  end: string;
  reported_at: string;
  claim: { says: string; record: string[] } | null;
  nodes: {
    id: string;
    bank: string;
    depth: number;
    type: string;
    caller: boolean;
  }[];
  hops: ReplayHop[];
  holds: {
    id: string;
    account: string;
    amount: number;
    asked_at: string | null;
    states: { at: string; state: string; basis: string | null; note: string }[];
  }[];
  evidence: { id: string; kind: string; text: string; known_at: string }[];
  rules: {
    id: string;
    bank: string;
    title: string;
    from: string;
    until: string | null;
    changed_tonight: boolean;
    text: string[];
  }[];
  moments: Moment[];
  marked_wrong: Correction[];
};
