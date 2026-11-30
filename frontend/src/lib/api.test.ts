// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, answerClarification, formatINR, reportAnswerSummary } from './api';

it('displays an unverified assistant answer rather than treating it as empty results', () => {
  expect(reportAnswerSummary({
    template: null, rows: [], meta: { assistant_answer: 'That is outside this app.' },
  })).toBe('AI response (not verified against records): That is outside this app.');
});

it('labels results from generated SQL for review', () => {
  expect(reportAnswerSummary({
    template: null, rows: [{ count: 1 }], meta: { generated_query: true },
  })).toContain('AI-generated query');
  expect(reportAnswerSummary({
    template: null, rows: [], meta: { generated_query: true },
  })).toContain('no matching records');
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('assistant query summaries', () => {
  it('explains which side owes a party balance', () => {
    const answer = (balance: number) => ({
      template: 'PARTY_BALANCE', rows: [{ party_name: 'Ramesh', balance_paise: balance }],
    });
    expect(reportAnswerSummary(answer(12500))).toBe('Ramesh owes the firm ₹125.00.');
    expect(reportAnswerSummary(answer(-12500))).toBe('The firm owes Ramesh ₹125.00.');
    expect(reportAnswerSummary(answer(0))).toBe('Ramesh has no outstanding balance.');
    expect(reportAnswerSummary(answer(Number.MAX_SAFE_INTEGER + 1)))
      .toBe('Balance unavailable (unsafe precision).');
  });

  it('reports the actual base quantity and refuses unsafe stock figures', () => {
    const answer = (quantity: number) => ({
      template: 'STOCK_LEVEL', rows: [{ product_name: 'Chana Dal', unit: 'g', quantity_base: quantity }],
    });
    expect(reportAnswerSummary(answer(51000))).toBe('Chana Dal stock: 51,000 g.');
    expect(reportAnswerSummary(answer(Number.MAX_SAFE_INTEGER + 1)))
      .toBe('Stock unavailable (unsafe precision).');
  });
});

describe('clarification answers', () => {
  it('reports an empty gateway error as an uncertain answer instead of returning undefined', async () => {
    vi.spyOn(api, 'POST').mockResolvedValue({
      response: new Response(null, { status: 502 }),
      data: undefined,
      error: undefined,
    });

    await expect(answerClarification('question', { value_text: 'rice' }))
      .rejects.toThrow('HTTP 502). Refresh the draft before retrying.');
  });

  describe('financial amounts', () => {
    it('displays exact paise and refuses unsafe numbers', () => {
      expect(formatINR(123456)).toBe('₹1,234.56');
      expect(formatINR(Number.MAX_SAFE_INTEGER)).toBe('₹9,00,71,99,25,47,409.91');
      expect(formatINR(Number.MAX_SAFE_INTEGER + 1)).toBe('Amount unavailable (unsafe precision)');
      expect(formatINR(1.5)).toBe('Amount unavailable (unsafe precision)');
    });
  });

  it('warns that a network failure may have an uncertain outcome', async () => {
    vi.spyOn(api, 'POST').mockRejectedValue(new TypeError('Failed to fetch'));
    await expect(answerClarification('question', { value_text: 'rice' }))
      .rejects.toThrow('Refresh the draft to check whether the answer was saved.');
  });
});
