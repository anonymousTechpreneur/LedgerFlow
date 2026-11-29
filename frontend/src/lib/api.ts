/**
 * Typed API client using openapi-fetch against LedgerFlow backend.
 * Base URL is relative in production (same origin via nginx proxy),
 * and /api in dev (Vite proxy → localhost:8000).
 */
import createClient from 'openapi-fetch';

// We use a loose type here — proper types generated from openapi.json at build time.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export const api = createClient<any>({ baseUrl: '/' });

api.use({
  onRequest({ request }) {
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method.toUpperCase())) {
      const csrf = document.cookie.match(/(?:^|;\s*)lf_csrf=([^;]+)/)?.[1];
      if (csrf) request.headers.set('X-CSRF-Token', decodeURIComponent(csrf));
    }
    return request;
  },
});

// ---- Convenience wrappers ----

export type FirmId = string;
export type SessionId = string;
export type PartyId = string;

export interface UtteranceRequest {
  text: string;
  speech_source?: string;
  stt_confidence?: number;
  active_session_id?: string | null;
  active_session_version?: number | null;
  client_request_id: string;
}

export interface UtteranceResult {
  run_id: string;
  trace_id: string;
  outcome: string;
  messages: { level: string; text: string }[];
  active_session: SessionView | null;
  clarification: ClarificationView | null;
  answer: Record<string, unknown> | null;
  transaction: TransactionView | null;
  transcript: { ignored_segments: string[] } | null;
  llm_used: boolean;
}

export interface SessionView {
  id: string;
  firm_id: string;
  kind: string;
  status: string;
  version: number;
  ready: boolean;
  issues: IssueView[];
  warnings: IssueView[];
  party: { id: string | null; label: string | null };
  lines: LineView[];
  amount_paise: number | null;
  total_paise: number | null;
  note: string | null;
  payments: { mode: string; amount_paise: number }[];
  open_clarification?: ClarificationView | null;
  committed_txn_id: string | null;
  updated_at: string;
}

export interface IssueView {
  code: string;
  severity: string;
  path: string;
  message: string;
  data: Record<string, unknown>;
}

export interface LineView {
  line_id: string;
  product: { id: string | null; label: string | null };
  quantity: string | null;
  unit: string | null;
  qty_display: string | null;
  rate_paise: number | null;
  rate_unit: string | null;
  amount_paise: number | null;
  issues: IssueView[];
}

export interface ClarificationView {
  id: string;
  kind: string;
  question: string;
  options: { key: string; label: string; value?: string }[];
}

export interface TransactionView {
  id: string;
  txn_no: string;
  txn_date: string;
  kind: string;
  total_paise: number;
}

export interface QueryResult {
  template: string | null;
  rows: Record<string, unknown>[];
  total: number;
  truncated: boolean;
  meta: Record<string, unknown>;
}

export interface PartyBalance {
  party_id: string;
  party_name: string;
  party_kind: string;
  locality: string | null;
  balance_paise: number;
  last_activity_at: string | null;
}

/** Fetch ledger balances for a firm */
export async function listBalances(firmId: FirmId): Promise<PartyBalance[]> {
  const { data, error } = await api.GET('/api/v1/firms/{firm_id}/balances', {
    params: { path: { firm_id: firmId } },
  });
  if (error) throw new Error(JSON.stringify(error));
  return data as PartyBalance[];
}

/** Submit utterance to pipeline */
export async function submitUtterance(
  firmId: FirmId,
  req: UtteranceRequest,
): Promise<UtteranceResult> {
  const { data, error } = await api.POST('/api/v1/firms/{firm_id}/utterances', {
    params: { path: { firm_id: firmId } },
    body: req,
  });
  if (error) throw new Error(JSON.stringify(error));
  return data as UtteranceResult;
}

/** Answer an open clarification */
export async function answerClarification(
  clarificationId: string,
  body: { option_key?: string; value_text?: string; unit?: string },
): Promise<UtteranceResult> {
  const { data, error } = await api.POST('/api/v1/clarifications/{clarification_id}/answer', {
    params: { path: { clarification_id: clarificationId } },
    body,
  });
  if (error) throw new Error(JSON.stringify(error));
  return data as UtteranceResult;
}

/** Run template query */
export async function runQuery(
  firmId: FirmId,
  template: string,
  params: Record<string, unknown> = {},
): Promise<QueryResult> {
  const { data, error } = await api.GET('/api/v1/firms/{firm_id}/query', {
    params: { path: { firm_id: firmId }, query: { template, params: JSON.stringify(params) } },
  });
  if (error) throw new Error(JSON.stringify(error));
  return data as QueryResult;
}

/** Fetch capabilities */
export async function getCapabilities() {
  const { data, error } = await api.GET('/api/v1/capabilities', {});
  if (error) throw new Error(JSON.stringify(error));
  return data;
}

/** Login */
export async function login(username: string, password: string) {
  const resp = await fetch('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
    credentials: 'include',
  });
  if (!resp.ok) throw new Error('Login failed');
  return resp.json();
}

export interface FirmView {
  id: string;
  name: string;
  short_code: string;
  is_active: boolean;
}

/** List firms */
export async function listFirms(): Promise<FirmView[]> {
  const resp = await fetch('/api/v1/firms', { credentials: 'include' });
  if (!resp.ok) throw new Error('Failed to load firms');
  return resp.json();
}

/** Create firm */
export async function createFirm(name: string, code: string): Promise<FirmView> {
  const csrf = document.cookie.match(/(?:^|;\s*)lf_csrf=([^;]+)/)?.[1] ?? '';
  const resp = await fetch('/api/v1/firms', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': decodeURIComponent(csrf) },
    body: JSON.stringify({ name, short_code: code }),
    credentials: 'include',
  });
  if (!resp.ok) throw new Error('Failed to create firm');
  return resp.json();
}

/** Logout */
export async function logout() {
  await fetch('/api/v1/auth/logout', { method: 'POST', credentials: 'include' });
}

/** Transcribe audio blob via Gemini AI Studio */
export async function transcribeAudio(firmId: FirmId, blob: Blob): Promise<{ text: string; confidence: number | null }> {
  const form = new FormData();
  form.append('file', blob, 'recording.wav');
  const csrf = document.cookie.match(/(?:^|;\s*)lf_csrf=([^;]+)/)?.[1] ?? '';
  const resp = await fetch(`/api/v1/firms/${firmId}/transcribe`, {
    method: 'POST',
    headers: { 'X-CSRF-Token': decodeURIComponent(csrf) },
    body: form,
    credentials: 'include',
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}));
    throw new Error(err.detail || 'Transcription failed');
  }
  return resp.json();
}

/** Format paise as ₹ string */
export function formatINR(paise: number): string {
  const rupees = paise / 100;
  return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(rupees);
}

/** Generate a random 16-char client request ID */
export function newRequestId(): string {
  return Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
}
