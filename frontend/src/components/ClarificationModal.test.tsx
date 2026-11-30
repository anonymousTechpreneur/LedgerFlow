// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ClarificationModal } from './ClarificationModal';
import { answerClarification } from '../lib/api';
import { AuthContext } from '../lib/auth';

vi.mock('../lib/api', () => ({ answerClarification: vi.fn() }));

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.clearAllMocks();
});

describe('clarification dictation', () => {
  it('limits choices while keeping creation and additional options accessible', () => {
    const options = Array.from({ length: 9 }, (_, i) => ({
      key: String(i), label: `Party ${i + 1}`, value: String(i),
    }));
    options.push({ key: 'new', label: 'Create a new party', value: 'new' });
    render(
      <ClarificationModal
        clarification={{ id: 'question', kind: 'CHOOSE_ONE', question: 'Choose', options }}
        onResolved={vi.fn()} onDismiss={vi.fn()}
      />,
    );
    expect(screen.getByText('Party 5')).toBeTruthy();
    expect(screen.queryByText('Party 6')).toBeNull();
    const buttons = screen.getAllByRole('button');
    expect(buttons.indexOf(screen.getByRole('button', { name: 'Create a new party' })))
      .toBeLessThan(buttons.indexOf(screen.getByRole('button', { name: 'Party 1' })));
    fireEvent.click(screen.getByRole('button', { name: /load more/i }));
    expect(screen.getByText('Party 9')).toBeTruthy();
  });

  it('allows text answers alongside options without submitting inserted text automatically', async () => {
    vi.mocked(answerClarification).mockResolvedValue({
      outcome: 'NEEDS_CLARIFICATION', messages: [],
      run_id: 'run', trace_id: 'trace', active_session: null, clarification: null,
      answer: null, transaction: null, transcript: null, llm_used: false,
    });
    const resolved = vi.fn();
    render(
      <ClarificationModal
        clarification={{
          id: 'question', kind: 'CHOOSE_ONE', question: 'Choose a party',
          options: [{ key: 'new', label: 'Create a new party', value: 'new' }],
        }}
        onResolved={resolved}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.getByText('Create a new party')).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/dictate with Wispr/i), {
      target: { value: 'create new party' },
    });
    expect(answerClarification).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(answerClarification).toHaveBeenCalledWith(
      'question', { value_text: 'create new party' },
    ));
    expect(resolved).toHaveBeenCalledOnce();
  });

  it('restores an unfinished dictated answer when the question is reopened', () => {
    const renderModal = () => render(
      <AuthContext.Provider value={{
        loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
        setAuth: vi.fn(), clearAuth: vi.fn(),
      }}>
        <ClarificationModal
          clarification={{ id: 'question', kind: 'PROVIDE_VALUE', question: 'Product name?', options: [] }}
          onResolved={vi.fn()} onDismiss={vi.fn()}
        />
      </AuthContext.Provider>,
    );
    const first = renderModal();
    fireEvent.change(screen.getByLabelText(/dictate with Wispr/i), {
      target: { value: 'Chana Dal' },
    });
    first.unmount();
    renderModal();
    expect((screen.getByLabelText(/dictate with Wispr/i) as HTMLInputElement).value).toBe('Chana Dal');
    expect(answerClarification).not.toHaveBeenCalled();
  });

  it('keeps an unrecognized edit in the input and shows why it was rejected', async () => {
    vi.mocked(answerClarification).mockResolvedValue({
      outcome: 'NOT_UNDERSTOOD', messages: [{ level: 'warning', text: 'Check the unit.' }],
      run_id: 'run', trace_id: 'trace', active_session: null, clarification: null,
      answer: null, transaction: null, transcript: null, llm_used: false,
    });
    const resolved = vi.fn();
    render(
      <ClarificationModal
        clarification={{ id: 'question', kind: 'CHOOSE_ONE', question: 'Payment?', options: [] }}
        onResolved={resolved} onDismiss={vi.fn()}
      />,
    );
    const input = screen.getByLabelText(/dictate with Wispr/i) as HTMLInputElement;
    fireEvent.change(input, { target: { value: 'change 2g badam to 100g' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Check the unit.')).toBeTruthy();
    expect(input.value).toBe('change 2g badam to 100g');
    expect(resolved).not.toHaveBeenCalled();
  });
});
