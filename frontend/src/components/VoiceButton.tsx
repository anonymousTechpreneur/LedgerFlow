/**
 * Voice recording component.
 * Uses MediaRecorder API to capture audio, then posts to /transcribe.
 * Falls back gracefully when mic or STT not available.
 */
import { useState, useRef, useCallback } from 'react';
import { Mic, Square } from 'lucide-react';
import { transcribeAudio } from '../lib/api';

interface VoiceButtonProps {
  firmId: string;
  onTranscript: (text: string, confidence?: number) => void;
  onError: (msg: string) => void;
  disabled?: boolean;
}

export function VoiceButton({ firmId, onTranscript, onError, disabled }: VoiceButtonProps) {
  const [recording, setRecording] = useState(false);
  const mediaRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);

  const start = useCallback(async () => {
    if (recording) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      chunksRef.current = [];
      mr.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: mr.mimeType || 'audio/webm' });
        try {
          const result = await transcribeAudio(firmId, blob);
          onTranscript(result.text, result.confidence ?? undefined);
        } catch (err) {
          onError(err instanceof Error ? err.message : 'Transcription failed');
        }
      };
      mr.start(250); // 250ms timeslices
      mediaRef.current = mr;
      setRecording(true);
    } catch {
      onError('Microphone access denied. Please allow microphone or type your input.');
    }
  }, [firmId, onTranscript, onError, recording]);

  const stop = useCallback(() => {
    mediaRef.current?.stop();
    mediaRef.current = null;
    setRecording(false);
  }, []);

  return (
    <div className="relative inline-flex">
      {recording && (
        <span className="recording-ring absolute inset-0 rounded-full bg-red-400/40" />
      )}
      <button
        type="button"
        disabled={disabled}
        onClick={recording ? stop : start}
        className={`relative z-10 flex h-14 w-14 items-center justify-center rounded-full shadow-lg
          focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2
          transition-all duration-200
          ${recording
            ? 'bg-red-500 text-white focus-visible:ring-red-500 hover:bg-red-600 scale-110'
            : 'bg-teal-600 text-white focus-visible:ring-teal-500 hover:bg-teal-700'
          }
          disabled:opacity-50 disabled:pointer-events-none`}
        aria-label={recording ? 'Stop recording' : 'Start voice input'}
      >
        {recording ? <Square size={22} /> : <Mic size={22} />}
      </button>
    </div>
  );
}
