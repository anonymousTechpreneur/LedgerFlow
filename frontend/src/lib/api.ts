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
  navigation?: {
    destination: 'HOME' | 'BALANCES' | 'INVENTORY' | 'HISTORY' | 'REPORTS' | 'SETTINGS';
    firm_id: string | null;
    party_id: string | null;
    product_id?: string | null;
  } | null;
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
  payments: { mode: string; amount_paise: number | null }[];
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
  rate_source?: 'last_sale' | 'last_purchase' | 'demo_reference' | null;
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

export interface TransactionDetail extends TransactionView {
  firm_id: string;
  party_id: string | null;
  party_name: string | null;
  status: string;
  reverses_txn_id: string | null;
  reversed_by_txn_id: string | null;
  note: string | null;
  confirmed_at: string;
  lines: {
    line_no: number;
    product_id: string;
    product_name: string;
    entered_qty: string;
    entered_unit: string;
    qty_base: number;
    qty_display: string;
    rate_paise: number;
    rate_unit: string;
    amount_paise: number;
  }[];
  payments: { mode: string; amount_paise: number | null }[];
}

export interface Dashboard {
  firm_id: string;
  firm_name: string;
  date: string;
  sales_paise: number;
  purchases_paise: number;
  received_paise: number;
  paid_paise: number;
  receivable_paise: number;
  payable_paise: number;
  product_count: number;
  low_stock_count: number;
  recent_transactions: {
    id: string;
    txn_no: string;
    kind: string;
    status: string;
    party_name: string | null;
    total_paise: number;
  }[];
}

export async function getDashboard(firmId: FirmId, day?: string): Promise<Dashboard> {
  const { data, error } = await api.GET('/api/v1/firms/{firm_id}/dashboard', {
    params: { path: { firm_id: firmId }, query: day ? { day } : {} },
  });
  if (error) throw new Error(JSON.stringify(error));
  if (!data) throw new Error('The server returned no dashboard.');
  return data as Dashboard;
}

export interface ProductDetail {
  id: string;
  firm_name: string;
  name: string;
  category: string | null;
  display_unit: string;
  is_loose: boolean;
  is_active: boolean;
  qty_base: number;
  qty_display: string;
  reorder_level_display: string;
  reference_purchase_paise?: number | null;
  reference_sale_paise?: number | null;
  reference_price_unit?: string | null;
  reference_price_source?: string | null;
  movements: {
    id: string;
    transaction_id: string | null;
    txn_no: string | null;
    reason: string;
    qty_base_signed: number;
    qty_display: string;
    created_at: string;
  }[];
  movements_truncated: boolean;
  prices: {
    transaction_id: string;
    txn_no: string;
    kind: string;
    status: string;
    party_name: string | null;
    entered_qty: string;
    entered_unit: string;
    rate_paise: number;
    rate_unit: string;
    confirmed_at: string;
  }[];
  prices_truncated: boolean;
}

export async function getProductDetail(firmId: FirmId, productId: string): Promise<ProductDetail> {
  const { data, error } = await api.GET('/api/v1/firms/{firm_id}/products/{product_id}', {
    params: { path: { firm_id: firmId, product_id: productId } },
  });
  if (error) throw new Error(JSON.stringify(error));
  if (!data) throw new Error('The server returned no product details.');
  return data as ProductDetail;
}

export interface StockAdjustment {
  product_id: string;
  quantity: string;
  unit: string;
  direction: 'IN' | 'OUT';
  reason: string;
  client_request_id: string;
  acknowledge_negative: boolean;
}

export class AdjustmentError extends Error {
  constructor(message: string, public status: number, public code: string) {
    super(message);
  }
}

export async function adjustStock(firmId: FirmId, adjustment: StockAdjustment): Promise<TransactionDetail> {
  const { data, error, response } = await api.POST('/api/v1/firms/{firm_id}/stock-adjustments', {
    params: { path: { firm_id: firmId } }, body: adjustment,
  });
  if (error) {
    const body: unknown = error;
    const detail = typeof body === 'object' && body !== null && 'error' in body
      ? body.error : null;
    const code = typeof detail === 'object' && detail !== null && 'code' in detail
      && typeof detail.code === 'string' ? detail.code : '';
    const message = typeof detail === 'object' && detail !== null && 'message' in detail
      && typeof detail.message === 'string' ? detail.message : 'Stock adjustment failed.';
    throw new AdjustmentError(message, response.status, code);
  }
  if (!data) throw new Error('The server returned no adjustment.');
  return data as TransactionDetail;
}

export async function getTransaction(transactionId: string): Promise<TransactionDetail> {
  const { data, error } = await api.GET('/api/v1/transactions/{txn_id}', {
    params: { path: { txn_id: transactionId } },
  });
  if (error) throw new Error(JSON.stringify(error));
  return data as TransactionDetail;
}

export async function reverseTransaction(transactionId: string, reason: string): Promise<TransactionDetail> {
  const { data, error } = await api.POST('/api/v1/transactions/{txn_id}/reverse', {
    params: { path: { txn_id: transactionId } }, body: { reason },
  });
  if (error) throw new Error(JSON.stringify(error));
  if (!data) throw new Error('The server returned no reversal.');
  return data as TransactionDetail;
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

export interface PartyStatement {
  firm_id: string;
  party_id: string;
  party_name: string;
  opening_paise: number;
  closing_paise: number;
  entries: {
    transaction_id: string;
    txn_no: string;
    kind: string;
    entry_type: string;
    amount_signed: number;
    running_balance_paise: number;
    confirmed_at: string;
  }[];
}

export interface PartyDetails {
  id: string;
  name: string;
  kind: 'CUSTOMER' | 'SUPPLIER' | 'BOTH';
  locality: string | null;
  phone_last4: string | null;
}

export async function getParty(partyId: PartyId): Promise<PartyDetails> {
  const { data, error } = await api.GET('/api/v1/parties/{party_id}', {
    params: { path: { party_id: partyId } },
  });
  if (error) throw new Error(JSON.stringify(error));
  return data as PartyDetails;
}

export async function updateParty(
  partyId: PartyId,
  changes: { name: string; kind: PartyDetails['kind']; locality: string; phone?: string },
): Promise<PartyDetails> {
  const { data, error } = await api.PATCH('/api/v1/parties/{party_id}', {
    params: { path: { party_id: partyId } }, body: changes,
  });
  if (error) throw new Error(JSON.stringify(error));
  return data as PartyDetails;
}

export async function getPartyStatement(firmId: FirmId, partyId: PartyId): Promise<PartyStatement> {
  const { data, error } = await api.GET('/api/v1/firms/{firm_id}/parties/{party_id}/statement', {
    params: { path: { firm_id: firmId, party_id: partyId } },
  });
  if (error) throw new Error(JSON.stringify(error));
  return data as PartyStatement;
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
export class UtteranceError extends Error {
  constructor(message: string, public code: string) {
    super(message);
  }
}

export async function submitUtterance(
  firmId: FirmId,
  req: UtteranceRequest,
): Promise<UtteranceResult> {
  const { data, error } = await api.POST('/api/v1/firms/{firm_id}/utterances', {
    params: { path: { firm_id: firmId } },
    body: req,
  });
  if (error) {
    const body: unknown = error;
    const detail = typeof body === 'object' && body !== null && 'error' in body ? body.error : null;
    const code = typeof detail === 'object' && detail !== null && 'code' in detail
      && typeof detail.code === 'string' ? detail.code : '';
    const message = typeof detail === 'object' && detail !== null && 'message' in detail
      && typeof detail.message === 'string' ? detail.message : 'Request failed.';
    throw new UtteranceError(message, code);
  }
  if (!data) throw new Error('The server returned no response.');
  return data as UtteranceResult;
}

/** Answer an open clarification */
export async function answerClarification(
  clarificationId: string,
  body: { option_key?: string; value_text?: string; unit?: string },
): Promise<UtteranceResult> {
  let result;
  try {
    result = await api.POST('/api/v1/clarifications/{clarification_id}/answer', {
      params: { path: { clarification_id: clarificationId } },
      body,
    });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error('Connection lost. Refresh the draft to check whether the answer was saved.');
    }
    throw error;
  }
  const { data, error, response } = result;
  if (!response.ok) {
    if (response.status >= 500) {
      throw new Error(`The server could not confirm the answer (HTTP ${response.status}). Refresh the draft before retrying.`);
    }
    const detail: unknown = typeof error === 'object' && error !== null && 'error' in error
      ? error.error : null;
    const message = typeof detail === 'object' && detail !== null && 'message' in detail
      && typeof detail.message === 'string' ? detail.message : 'Unable to answer this question.';
    throw new Error(message);
  }
  if (!data) throw new Error('The server returned no answer. Refresh the draft before retrying.');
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
interface AuthResult {
  user: { username: string };
  business: { id: string };
}

export async function login(username: string, password: string) {
  const resp = await fetch('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
    credentials: 'include',
  });
  if (!resp.ok) throw new Error(resp.status === 401
    ? 'Invalid username or password.'
    : `Sign-in failed (HTTP ${resp.status}).`);
  return resp.json() as Promise<AuthResult>;
}

/** Create the first business owner, if server setup is enabled. */
export async function setupOwner(businessName: string, username: string, password: string) {
  let response: Response;
  try {
    response = await fetch('/api/v1/auth/setup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ business_name: businessName, username, password }),
      credentials: 'include',
    });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error('Connection lost. If setup may have succeeded, try signing in before retrying.');
    }
    throw error;
  }
  if (!response.ok) {
    throw new Error('First-time setup is unavailable or the details are invalid. Try signing in if an owner already exists.');
  }
  return response.json() as Promise<AuthResult>;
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

/** Transcribe audio blob via Groq Whisper. */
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
  if (!Number.isSafeInteger(paise)) return 'Amount unavailable (unsafe precision)';
  return formatExactPaise(BigInt(paise));
}

export function formatExactPaise(paise: bigint): string {
  const magnitude = paise < 0n ? -paise : paise;
  return `${paise < 0n ? '-' : ''}₹${(magnitude / 100n).toLocaleString('en-IN')}.${(magnitude % 100n).toString().padStart(2, '0')}`;
}

export function reportAnswerSummary(answer: Record<string, unknown> | null): string | null {
  if (!answer) return null;
  const assistantMeta = answer.meta;
  if (assistantMeta && typeof assistantMeta === 'object'
    && 'assistant_answer' in assistantMeta && typeof assistantMeta.assistant_answer === 'string'
    && assistantMeta.assistant_answer.trim()) {
    return `AI response (not verified against records): ${assistantMeta.assistant_answer}`;
  }
  if (assistantMeta && typeof assistantMeta === 'object'
    && 'generated_query' in assistantMeta && assistantMeta.generated_query === true) {
    return Array.isArray(answer.rows) && answer.rows.length
      ? 'AI-generated query: check that these results match your question.'
      : 'AI-generated query found no matching records; check the interpretation.';
  }
  if (['PARTY_BALANCE', 'STOCK_LEVEL'].includes(String(answer.template))
    && Array.isArray(answer.rows) && answer.rows.length === 1) {
    const row: unknown = answer.rows[0];
    if (!row || typeof row !== 'object') return null;
    if (answer.template === 'PARTY_BALANCE' && 'party_name' in row
      && typeof row.party_name === 'string' && 'balance_paise' in row
      && typeof row.balance_paise === 'number') {
      if (!Number.isSafeInteger(row.balance_paise)) return 'Balance unavailable (unsafe precision).';
      if (row.balance_paise === 0) return `${row.party_name} has no outstanding balance.`;
      const amount = formatExactPaise(BigInt(Math.abs(row.balance_paise)));
      return row.balance_paise > 0
        ? `${row.party_name} owes the firm ${amount}.`
        : `The firm owes ${row.party_name} ${amount}.`;
    }
    if (answer.template === 'STOCK_LEVEL' && 'product_name' in row
      && typeof row.product_name === 'string' && 'unit' in row && typeof row.unit === 'string'
      && 'quantity_base' in row && typeof row.quantity_base === 'number') {
      if (!Number.isSafeInteger(row.quantity_base)) return 'Stock unavailable (unsafe precision).';
      return `${row.product_name} stock: ${row.quantity_base.toLocaleString('en-IN')} ${row.unit}.`;
    }
  }
  if (!['SALES_SUMMARY', 'PURCHASE_SUMMARY'].includes(String(answer.template))) return null;
  if (answer.truncated) return 'This report is incomplete. Choose a narrower date range for a total.';
  const meta = answer.meta;
  if (!meta || typeof meta !== 'object' || !('net_total_paise' in meta)
    || typeof meta.net_total_paise !== 'string' || !/^-?\d+$/.test(meta.net_total_paise)
    || !('from_date' in meta) || typeof meta.from_date !== 'string'
    || !('to_date' in meta) || typeof meta.to_date !== 'string') return null;
  const kind = answer.template === 'SALES_SUMMARY' ? 'sales' : 'purchases';
  return `Net ${kind} from ${meta.from_date} to ${meta.to_date}: ${formatExactPaise(BigInt(meta.net_total_paise))}.`;
}

/** Generate a unique client request ID for safe retries. */
export function newRequestId(): string {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  if (!globalThis.crypto?.getRandomValues) throw new Error('Secure request IDs are unavailable.');
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
