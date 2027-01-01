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
  const response = await fetch(`/api/${path}`, {
    method,
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json();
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
    retry: false,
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
  linked_cases: string[];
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
  message: string;
  created_at: string;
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
