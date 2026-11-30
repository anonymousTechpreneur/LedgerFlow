import { useEffect, useRef, useState } from 'react';
import { newRequestId, submitUtterance, UtteranceError, type UtteranceRequest, type UtteranceResult } from './api';

type Pending = { firmId: string; request: UtteranceRequest };

function readPending(key: string, firmId: string): Pending | null {
  const saved = localStorage.getItem(key);
  if (!saved) return null;
  const value: unknown = JSON.parse(saved);
  if (!value || typeof value !== 'object' || !('firmId' in value) || value.firmId !== firmId
    || !('request' in value) || !value.request || typeof value.request !== 'object'
    || !('text' in value.request) || typeof value.request.text !== 'string'
    || !('client_request_id' in value.request) || typeof value.request.client_request_id !== 'string') {
    throw new Error('The saved request is invalid.');
  }
  return value as Pending;
}

export function useRetryableUtterance(firmId: string | null, sessionId: string | null) {
  const key = firmId ? `ledgerflow:utterance:${firmId}:${sessionId ?? 'new'}` : null;
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [alreadyReceived, setAlreadyReceived] = useState(false);
  const [loading, setLoading] = useState(false);
  const sending = useRef(false);

  useEffect(() => {
    setPending(null);
    setAlreadyReceived(false);
    setError(null);
    if (!key || !firmId) return;
    try {
      setPending(readPending(key, firmId));
    } catch {
      setError('Cannot safely read the saved request on this device. Check browser storage.');
    }
  }, [key, firmId]);

  async function send(request: UtteranceRequest, targetFirm: string): Promise<UtteranceResult | null> {
    if (!key || sending.current) return null;
    const entry = { firmId: targetFirm, request };
    try {
      localStorage.setItem(key, JSON.stringify(entry));
      setPending(entry);
    } catch {
      setError('Cannot save this request on the device. Check browser storage before sending.');
      return null;
    }
    sending.current = true;
    setLoading(true);
    setError(null);
    try {
      const result = await submitUtterance(targetFirm, request);
      localStorage.removeItem(key);
      setPending(null);
      setAlreadyReceived(false);
      return result;
    } catch (failure) {
      if (failure instanceof UtteranceError && failure.code === 'REQUEST_ALREADY_RECEIVED') {
        setAlreadyReceived(true);
        setError('The server received this request. Check drafts and history before clearing it.');
      } else {
        setError(`The request may have been received. Retry the same request or check drafts and history. ${
          failure instanceof Error ? failure.message : 'Request failed.'
        }`);
      }
      return null;
    } finally {
      sending.current = false;
      setLoading(false);
    }
  }

  async function submit(text: string, version?: number, source = 'wispr_dictation') {
    if (!firmId || pending || error || !text.trim()) return null;
    let requestId: string;
    try {
      requestId = newRequestId();
    } catch {
      setError('Secure request IDs are unavailable in this browser.');
      return null;
    }
    return send({
      text: text.trim(), speech_source: source, active_session_id: sessionId,
      active_session_version: version ?? null, client_request_id: requestId,
    }, firmId);
  }

  async function retry() {
    if (!pending || alreadyReceived || pending.firmId !== firmId) return null;
    return send(pending.request, pending.firmId);
  }

  function clearAfterChecking() {
    if (!key || loading) return;
    try {
      localStorage.removeItem(key);
      setPending(null);
      setError(null);
      setAlreadyReceived(false);
    } catch {
      setError('Cannot clear the saved request. Check browser storage.');
    }
  }

  return { submit, retry, clearAfterChecking, pending, error, loading, alreadyReceived };
}
