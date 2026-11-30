import { useEffect, useState } from 'react';
import { useAuth } from './auth';

type DraftText = { key: string | null; text: string; error: string | null };

function readDraft(key: string | null): DraftText {
  if (!key) return { key, text: '', error: null };
  try {
    return { key, text: localStorage.getItem(key) ?? '', error: null };
  } catch {
    return { key, text: '', error: 'Cannot read saved text on this device. Check browser storage.' };
  }
}

export function usePersistentText(firmId: string | null, editor: string) {
  const { businessId, username } = useAuth();
  const key = businessId && username && firmId
    ? `ledgerflow:text:${[businessId, username, firmId, editor].map(encodeURIComponent).join(':')}`
    : null;
  const [draft, setDraft] = useState<DraftText>(() => readDraft(key));

  useEffect(() => {
    setDraft(readDraft(key));
  }, [key]);

  function setText(text: string) {
    if (!key) {
      setDraft({ key, text, error: 'Text cannot be saved on this device without an active account.' });
      return;
    }
    try {
      if (text) localStorage.setItem(key, text);
      else localStorage.removeItem(key);
      setDraft({ key, text, error: null });
    } catch {
      setDraft({
        key, text,
        error: 'Text could not be saved on this device. Previously saved text may reappear.',
      });
    }
  }

  function clearIfMatches(submitted: string) {
    if (!key || draft.key !== key || draft.error || draft.text.trim() !== submitted.trim()) return;
    try {
      const saved = localStorage.getItem(key);
      if (saved !== null && saved.trim() !== submitted.trim()) {
        setDraft({ key, text: saved, error: null });
        return;
      }
      localStorage.removeItem(key);
      setDraft({ key, text: '', error: null });
    } catch {
      setDraft({
        key, text: draft.text,
        error: 'Sent text could not be cleared from this device. Check browser storage.',
      });
    }
  }

  return {
    text: draft.key === key ? draft.text : '',
    error: draft.key === key ? draft.error : null,
    setText,
    clearIfMatches,
  };
}
