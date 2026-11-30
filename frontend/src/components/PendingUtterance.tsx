import { Button } from './ui';

interface Props {
  text: string;
  error: string | null;
  loading: boolean;
  alreadyReceived: boolean;
  onRetry: () => void;
  onClear: () => void;
}

export function PendingUtterance({ text, error, loading, alreadyReceived, onRetry, onClear }: Props) {
  return <div role="alert" className="space-y-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
    <p>{error ?? 'A previously sent request still needs a response.'}</p>
    <p className="break-words">Request: {text}</p>
    {!alreadyReceived && <Button size="sm" disabled={loading} onClick={onRetry}>
      {loading ? 'Retrying…' : 'Retry same request'}
    </Button>}
    <Button size="sm" variant="secondary" disabled={loading} onClick={onClear}>
      I checked drafts and history
    </Button>
  </div>;
}
