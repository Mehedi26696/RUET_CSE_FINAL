import type { Exchange } from "@/lib/api";

export const BANKS = [
  { id: "BCB", name: "Byte City Bank" },
  { id: "DOEL", name: "Doel Wallet" },
  { id: "NEON", name: "Neon Bank" },
  { id: "OHB", name: "Old Harbour Bank" },
  { id: "SKY", name: "Skyline Bank" },
];

const numbers = new Intl.NumberFormat("en-BD", { maximumFractionDigits: 2 });
const dollars = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 8,
});
const stamp = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Dhaka",
});
const hhmmss = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZone: "Asia/Dhaka",
});

export const integer = (value?: number | null) => value == null ? "—" : numbers.format(value);
export const bdt = (value?: number | null) => value == null ? "—" : "৳" + numbers.format(value);
export const usd = (value?: number | null) => value == null ? "—" : dollars.format(value);
export const timestamp = (value?: string | null) => value && Number.isFinite(Date.parse(value)) ? stamp.format(new Date(value)) : "—";
export const clockTime = (value?: string | null) => value && Number.isFinite(Date.parse(value)) ? hhmmss.format(new Date(value)) : "—";
export const label = (value?: string | null) => value
  ? ({
    LAPSED: "Expired", STARTED: "Awaiting response", BANK_REJECTION: "Bank rejection",
    DONE: "Processed", RECOVERED: "Recovery recorded", PARTIAL: "Partial recovery recorded",
    RULE_SELECTION: "Policy selection", UNSURE: "Agent uncertainty", DECISION: "Agent decision",
    MESSAGE: "Incoming message", SEND_CODE: "Request OTP verification", CALLER_UPDATE: "Caller update",
    ACTION_RESULT: "Bank response", ACTION_REQUEST: "Action request", EVIDENCE_SUFFICIENT: "Evidence sufficient",
    account: "Account lookup", transfer: "Transaction lookup", transfers: "Transfer history lookup",
    attachment: "Evidence collection", wait: "Wait for evidence or response",
    action: "Action decision", close: "Closure decision",
  } as Record<string, string>)[value] || value.replaceAll("_", " ").toLowerCase().replace(/^./, (letter) => letter.toUpperCase())
  : "—";
export const caseName = (row: { city_case_id?: string | null; id: string }) => row.city_case_id || row.id;
export const sameText = (query: string, ...values: (string | null | undefined)[]) => values.join(" ").toLowerCase().includes(query.trim().toLowerCase());
export const exchangeNote = (data: Exchange) => data.usd_to_bdt
  ? "Indicative BDT at " + bdt(data.usd_to_bdt) + " per USD" + (data.exchange_rate_as_of ? " (" + data.exchange_rate_as_of + ")" : "")
  : "Indicative BDT rate unavailable";
