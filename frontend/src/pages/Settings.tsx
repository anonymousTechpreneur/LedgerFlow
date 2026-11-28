/**
 * Settings page: profile, firm info, export all data, logout.
 */
import { logout } from '../lib/api';
import { useAuth } from '../lib/auth';
import { useNavigate } from 'react-router-dom';
import { Card, Button, SectionHeader, AlertBar } from '../components/ui';
import { useState } from 'react';

export function SettingsPage() {
  const { username, businessId, activeFirmId, clearAuth } = useAuth();
  const navigate = useNavigate();
  const [msg, setMsg] = useState<string | null>(null);

  const handleLogout = async () => {
    try {
      await logout();
    } finally {
      clearAuth();
      navigate('/login', { replace: true });
    }
  };

  const exportAll = (format: 'csv' | 'pdf', type: 'transactions' | 'balances') => {
    if (!activeFirmId) return;
    window.open(`/api/v1/firms/${activeFirmId}/export?format=${format}&type=${type}`, '_blank');
  };

  return (
    <div className="space-y-6 pb-24">
      <SectionHeader title="Settings" />

      {msg && <AlertBar level="info" text={msg} />}

      {/* Profile */}
      <Card className="p-4 space-y-2">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Account</p>
        <div className="flex items-center justify-between">
          <div>
            <p className="font-semibold text-slate-900">{username ?? '—'}</p>
            <p className="text-xs text-slate-500">{businessId ?? 'No business ID'}</p>
          </div>
        </div>
      </Card>

      {/* Firm */}
      <Card className="p-4 space-y-2">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Active Firm</p>
        <p className="text-sm text-slate-700">{activeFirmId ?? 'None selected'}</p>
      </Card>

      {/* Exports */}
      <Card className="p-4 space-y-3">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Export Data</p>
        <div className="grid grid-cols-2 gap-2">
          <Button variant="secondary" size="sm" onClick={() => exportAll('csv', 'transactions')}>Transactions CSV</Button>
          <Button variant="secondary" size="sm" onClick={() => exportAll('csv', 'balances')}>Balances CSV</Button>
          <Button variant="secondary" size="sm" onClick={() => exportAll('pdf', 'transactions')}>Transactions PDF</Button>
          <Button variant="secondary" size="sm" onClick={() => exportAll('pdf', 'balances')}>Statement PDF</Button>
        </div>
      </Card>

      {/* App info */}
      <Card className="p-4 space-y-1">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-400">About</p>
        <p className="text-sm text-slate-700">LedgerFlow v0.1.0</p>
        <p className="text-xs text-slate-500">Voice-first business ledger for Indian retailers</p>
        <a
          href="/api/v1/health"
          target="_blank"
          className="text-xs text-teal-600 underline hover:text-teal-700"
        >
          API health check ↗
        </a>
      </Card>

      {/* Logout */}
      <Button variant="danger" className="w-full" onClick={() => void handleLogout()}>
        Sign out
      </Button>
    </div>
  );
}
