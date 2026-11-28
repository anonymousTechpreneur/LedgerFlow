/**
 * Home screen: active draft sessions + new session voice button.
 */
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { PlusCircle } from 'lucide-react';
import { api, submitUtterance, newRequestId, type UtteranceResult, type SessionView } from '../lib/api';
import { useAuth } from '../lib/auth';
import { SessionCard } from '../components/SessionCard';
import { VoiceButton } from '../components/VoiceButton';
import { EmptyState, Spinner, AlertBar, Button } from '../components/ui';

export function HomePage() {
  const { activeFirmId } = useAuth();
  const qc = useQueryClient();
  const [sessions, setSessions] = useState<SessionView[]>([]);
  const [newText, setNewText] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Fetch open sessions on mount
  useQuery({
    queryKey: ['sessions', activeFirmId],
    enabled: !!activeFirmId,
    queryFn: async () => {
      const { data } = await api.GET('/api/v1/firms/{firm_id}/sessions', {
        params: { path: { firm_id: activeFirmId! } },
      });
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const rows = (data as any)?.items ?? [];
      setSessions(rows);
      return rows;
    },
    staleTime: 10_000,
  });

  const submit = async (text: string, source = 'wispr_dictation', conf?: number) => {
    if (!text.trim() || !activeFirmId) return;
    setLoading(true);
    setError(null);
    try {
      const result = await submitUtterance(activeFirmId, {
        text: text.trim(),
        speech_source: source,
        stt_confidence: conf,
        active_session_id: null,
        client_request_id: newRequestId(),
      });
      setNewText('');
      handleResult(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed');
    } finally {
      setLoading(false);
    }
  };

  const handleResult = (result: UtteranceResult) => {
    if (result.active_session) {
      setSessions((prev) => {
        const idx = prev.findIndex((s) => s.id === result.active_session!.id);
        if (idx >= 0) {
          const next = [...prev];
          next[idx] = result.active_session!;
          return next;
        }
        return [result.active_session!, ...prev];
      });
    }
    void qc.invalidateQueries({ queryKey: ['sessions', activeFirmId] });
  };

  if (!activeFirmId) {
    return (
      <EmptyState icon="🏪" title="No firm selected" subtitle="Set up your firm in Settings" />
    );
  }

  return (
    <div className="space-y-4 pb-24">
      {/* New session input bar */}
      <div className="sticky top-0 z-30 bg-slate-50/95 backdrop-blur py-3 space-y-2">
        <div className="flex items-center gap-2">
          <VoiceButton
            firmId={activeFirmId}
            disabled={loading}
            onTranscript={(txt, conf) => void submit(txt, 'google_stt', conf)}
            onError={(msg) => setError(msg)}
          />
          <input
            className="flex-1 rounded-xl border border-slate-300 px-4 py-3 text-sm shadow-sm
              focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:opacity-50"
            placeholder="Speak or type… 'Ramesh ka 5 kg aata, 2 kg chawal'"
            value={newText}
            disabled={loading}
            onChange={(e) => setNewText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') void submit(newText); }}
          />
          <Button
            size="sm"
            disabled={loading || !newText.trim()}
            onClick={() => void submit(newText)}
          >
            {loading ? <Spinner size={16} /> : <PlusCircle size={18} />}
          </Button>
        </div>
        {error && <AlertBar level="error" text={error} />}
      </div>

      {/* Session cards */}
      {sessions.length === 0 ? (
        <EmptyState
          icon="🎙️"
          title="No active sessions"
          subtitle="Start by speaking or typing an order above"
        />
      ) : (
        sessions.map((sess) => (
          <SessionCard
            key={sess.id}
            session={sess}
            firmId={activeFirmId}
            onUpdate={handleResult}
          />
        ))
      )}
    </div>
  );
}
