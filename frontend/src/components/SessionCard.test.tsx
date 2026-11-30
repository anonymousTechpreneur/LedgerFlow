// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SessionCard } from './SessionCard';
import { submitUtterance, type SessionView } from '../lib/api';

vi.mock('../lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../lib/api')>(),
  submitUtterance: vi.fn(),
}));

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.clearAllMocks();
});

describe('transaction review', () => {
  it('labels a reused price so it can be reviewed before saving', () => {
    const session: SessionView = {
      id: 'draft', firm_id: 'firm', kind: 'SALE', status: 'DRAFT', version: 1,
      ready: false, issues: [], warnings: [], party: { id: 'party', label: 'Ravi' },
      lines: [{
        line_id: 'L1', product: { id: 'rice', label: 'Rice' }, quantity: '2', unit: 'kg',
        qty_display: '2 kg', rate_paise: 12000, rate_unit: 'kg', rate_source: 'last_sale',
        amount_paise: 24000, issues: [],
      }],
      amount_paise: null, total_paise: 24000, note: null, payments: [],
      committed_txn_id: null, updated_at: '2026-01-03T00:00:00Z',
    };
    render(<SessionCard session={session} firmId="firm" firmName="Firm" onUpdate={vi.fn()} />);
    expect(screen.getByText('Last sale price')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Change price for Rice (L1)' }));
    expect((screen.getByLabelText('Type or dictate a draft update') as HTMLInputElement).value)
      .toBe('change rate of L1 to ');
  });

  it('starts another item on the current draft without posting it', async () => {
    const session: SessionView = {
      id: 'draft', firm_id: 'firm', kind: 'PURCHASE', status: 'READY', version: 3,
      ready: true, issues: [], warnings: [], party: { id: 'party', label: 'Supplier' },
      lines: [], amount_paise: null, total_paise: 12000, note: null, payments: [],
      committed_txn_id: null, updated_at: '2026-01-03T00:00:00Z',
    };
    vi.mocked(submitUtterance).mockResolvedValue({
      run_id: 'run', trace_id: 'trace', outcome: 'DRAFT_UPDATED', messages: [],
      active_session: session, clarification: null, answer: null, transaction: null,
      transcript: null, llm_used: false,
    });
    render(<SessionCard session={session} firmId="firm" firmName="Firm" onUpdate={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Add another item' }));
    await waitFor(() => expect(submitUtterance).toHaveBeenCalledWith(
      'firm', expect.objectContaining({
        text: 'add item', active_session_id: 'draft', active_session_version: 3,
      }),
    ));
  });

  it('shows each payment part before a ready draft can be confirmed', () => {
    const session: SessionView = {
      id: 'draft', firm_id: 'firm', kind: 'SALE', status: 'READY', version: 1,
      ready: true, issues: [], warnings: [], party: { id: 'party', label: 'Ravi' },
      lines: [], amount_paise: null, total_paise: 12000, note: null,
      payments: [{ mode: 'CASH', amount_paise: 5000 }, { mode: 'UDHAAR', amount_paise: 7000 }],
      committed_txn_id: null, updated_at: '2026-01-03T00:00:00Z',
    };
    render(<SessionCard session={session} firmId="firm" firmName="First firm" onUpdate={vi.fn()} />);
    expect(screen.getByText('Firm: First firm')).toBeTruthy();
    expect(screen.getByText(/CASH:.*50/)).toBeTruthy();
    expect(screen.getByText(/UDHAAR:.*70/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Confirm & Save' })).toBeTruthy();
  });

  it('prevents a second confirmation while an uncertain request can be retried', async () => {
    const session: SessionView = {
      id: 'draft', firm_id: 'firm', kind: 'SALE', status: 'READY', version: 3,
      ready: true, issues: [], warnings: [], party: { id: 'party', label: 'Ravi' },
      lines: [], amount_paise: null, total_paise: 12000, note: null, payments: [],
      committed_txn_id: null, updated_at: '2026-01-03T00:00:00Z',
    };
    vi.mocked(submitUtterance).mockRejectedValueOnce(new Error('Network failed'));
    render(<SessionCard session={session} firmId="firm" firmName="Firm" onUpdate={vi.fn()} />);
    fireEvent.click(screen.getByText('Confirm & Save'));
    await screen.findByText('Retry same request');
    expect(screen.getByRole('button', { name: 'Confirm & Save' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('Request: confirm')).toBeTruthy();
  });

  it('does not confirm a draft while an update is still unsent', () => {
    const session: SessionView = {
      id: 'draft', firm_id: 'firm', kind: 'SALE', status: 'READY', version: 3,
      ready: true, issues: [], warnings: [], party: { id: 'party', label: 'Ravi' },
      lines: [], amount_paise: null, total_paise: 12000, note: null, payments: [],
      committed_txn_id: null, updated_at: '2026-01-03T00:00:00Z',
    };
    render(<SessionCard session={session} firmId="firm" firmName="Firm" onUpdate={vi.fn()} />);
    const input = screen.getByLabelText('Type or dictate a draft update');
    fireEvent.change(input, { target: { value: 'change the rate' } });
    expect(screen.getByRole('button', { name: 'Confirm & Save' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByRole('button', { name: 'Cancel order' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByText(/Send or clear the unfinished draft update/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Clear update' }));
    expect(screen.getByRole('button', { name: 'Confirm & Save' }).hasAttribute('disabled')).toBe(false);
  });

  it('keeps a paused order question closed until the order is resumed', () => {
    const session: SessionView = {
      id: 'draft', firm_id: 'firm', kind: 'SALE', status: 'PAUSED', version: 3,
      ready: false, issues: [], warnings: [], party: { id: 'party', label: 'Ravi' },
      lines: [], amount_paise: null, total_paise: null, note: null, payments: [],
      open_clarification: { id: 'question', kind: 'PROVIDE_VALUE', question: 'Which quantity?', options: [] },
      committed_txn_id: null, updated_at: '2026-01-03T00:00:00Z',
    };
    const view = render(<SessionCard session={session} firmId="firm" firmName="Firm" onUpdate={vi.fn()} />);
    expect(screen.queryByText('Which quantity?')).toBeNull();
    expect(screen.getByText('Resume order')).toBeTruthy();
    view.rerender(<SessionCard session={{ ...session, status: 'DRAFT' }}
      firmId="firm" firmName="Firm" onUpdate={vi.fn()} />);
    expect(screen.getByText('Which quantity?')).toBeTruthy();
  });
});
