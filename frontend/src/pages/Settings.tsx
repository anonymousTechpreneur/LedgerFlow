/**
 * Settings page: profile, firm info, export all data, logout.
 */
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { logout, listFirms, createFirm } from '../lib/api';
import { useAuth } from '../lib/auth';
import { useNavigate } from 'react-router-dom';
import { Card, Button, SectionHeader } from '../components/ui';

export function SettingsPage() {
  const { username, businessId, activeFirmId, setAuth, clearAuth } = useAuth();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [firmName, setFirmName] = useState('');
  const [firmCode, setFirmCode] = useState('');
  const [firmErr, setFirmErr] = useState<string | null>(null);

  const { data: firms = [] } = useQuery({
    queryKey: ['firms'],
    queryFn: listFirms,
  });

  const handleCreateFirm = async () => {
    if (!firmName.trim() || !firmCode.trim()) return;
    setFirmErr(null);
    try {
      const created = await createFirm(firmName.trim(), firmCode.trim().toUpperCase());
      setAuth({ activeFirmId: created.id });
      setFirmName('');
      setFirmCode('');
      void qc.invalidateQueries({ queryKey: ['firms'] });
    } catch {
      setFirmErr('Failed to create firm');
    }
  };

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
      <Card className="p-4 space-y-3">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Active Firm</p>
        {firms.length > 0 ? (
          <select
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
            value={activeFirmId ?? ''}
            onChange={(e) => setAuth({ activeFirmId: e.target.value || null })}
          >
            <option value="">Select a firm…</option>
            {firms.map((f) => (
              <option key={f.id} value={f.id}>{f.name} ({f.short_code})</option>
            ))}
          </select>
        ) : (
          <p className="text-sm text-slate-500">No firms found.</p>
        )}
        <div className="flex gap-2 pt-1">
          <input
            className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
            placeholder="New firm name"
            value={firmName}
            onChange={(e) => setFirmName(e.target.value)}
          />
          <input
            className="w-24 rounded-lg border border-slate-300 px-3 py-1.5 text-sm uppercase"
            placeholder="Code"
            value={firmCode}
            onChange={(e) => setFirmCode(e.target.value)}
          />
          <Button size="sm" onClick={() => void handleCreateFirm()} disabled={!firmName.trim() || !firmCode.trim()}>
            Add
          </Button>
        </div>
        {firmErr && <p className="text-xs text-red-600">{firmErr}</p>}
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
