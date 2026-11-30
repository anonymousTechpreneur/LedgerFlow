import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { formatINR, getParty, getPartyStatement, updateParty, type PartyDetails } from '../lib/api';
import { useAuth } from '../lib/auth';
import { AlertBar, Button, Card, EmptyState, SectionHeader, Spinner } from '../components/ui';

function balanceLabel(value: number): string {
  return value > 0 ? 'To receive' : value < 0 ? 'To pay' : 'Settled';
}

export function PartyLedgerPage() {
  const { partyId } = useParams();
  const { activeFirmId } = useAuth();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState('');
  const [kind, setKind] = useState<PartyDetails['kind']>('CUSTOMER');
  const [locality, setLocality] = useState('');
  const [phone, setPhone] = useState('');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ level: 'error' | 'success'; text: string } | null>(null);
  useEffect(() => {
    setEditing(false);
    setPhone('');
    setMessage(null);
  }, [partyId, activeFirmId]);
  const query = useQuery({
    queryKey: ['party-statement', activeFirmId, partyId],
    enabled: !!activeFirmId && !!partyId,
    queryFn: () => getPartyStatement(activeFirmId!, partyId!),
  });
  const partyQuery = useQuery({
    queryKey: ['party', partyId],
    enabled: !!partyId,
    queryFn: () => getParty(partyId!),
  });

  const startEditing = () => {
    if (!partyQuery.data) return;
    setName(partyQuery.data.name);
    setKind(partyQuery.data.kind);
    setLocality(partyQuery.data.locality ?? '');
    setPhone('');
    setMessage(null);
    setEditing(true);
  };
  const save = async () => {
    if (!partyId || !name.trim()) return;
    setSaving(true);
    setMessage(null);
    try {
      await updateParty(partyId, {
        name: name.trim(), kind, locality: locality.trim(),
        ...(phone.trim() ? { phone: phone.trim() } : {}),
      });
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['party', partyId] }),
        qc.invalidateQueries({ queryKey: ['party-statement'] }),
        qc.invalidateQueries({ queryKey: ['balances'] }),
        qc.invalidateQueries({ queryKey: ['sessions'] }),
      ]);
      setEditing(false);
      setMessage({ level: 'success', text: 'Party details saved.' });
    } catch (error) {
      setMessage({ level: 'error', text: error instanceof Error ? error.message : 'Failed to save details.' });
    } finally {
      setSaving(false);
    }
  };

  if (!activeFirmId || !partyId) {
    return <EmptyState icon="📒" title="Select a firm and party" />;
  }
  if (query.isLoading) return <Spinner />;
  if (query.error) return <AlertBar level="error" text="Failed to load this party's ledger." />;
  if (!query.data) return <AlertBar level="error" text="The server returned no ledger." />;

  const statement = query.data;
  return (
    <div className="space-y-4 pb-24">
      <Link to="/balances" className="text-sm text-teal-700">← All party balances</Link>
      <SectionHeader title={statement.party_name} />
      {message && <AlertBar level={message.level} text={message.text} />}
      <Card className="space-y-2 p-4">
        <div className="flex items-center justify-between">
          <p className="font-medium">Party details</p>
          {!editing && <Button size="sm" variant="secondary" onClick={startEditing} disabled={!partyQuery.data}>Edit</Button>}
        </div>
        {partyQuery.isLoading && <Spinner size={16} />}
        {partyQuery.error && <AlertBar level="error" text="Failed to load party details." />}
        {partyQuery.data && !editing && (
          <p className="text-sm text-slate-600">
            {partyQuery.data.kind} · {partyQuery.data.locality || 'No locality'} · {partyQuery.data.phone_last4 ? `Phone ending ${partyQuery.data.phone_last4}` : 'No phone'}
          </p>
        )}
        {editing && (
          <div className="space-y-2">
            <label className="block text-sm">Name
              <input className="mt-1 w-full rounded-lg border px-3 py-2" value={name}
                maxLength={120} onChange={(event) => setName(event.target.value)} />
            </label>
            <label className="block text-sm">Type
              <select className="mt-1 w-full rounded-lg border px-3 py-2" value={kind}
                onChange={(event) => {
                  const value = event.target.value;
                  if (value === 'CUSTOMER' || value === 'SUPPLIER' || value === 'BOTH') setKind(value);
                  else setMessage({ level: 'error', text: 'Invalid party type.' });
                }}>
                <option value="CUSTOMER">Customer</option><option value="SUPPLIER">Supplier</option>
                <option value="BOTH">Customer and supplier</option>
              </select>
            </label>
            <label className="block text-sm">Locality
              <input className="mt-1 w-full rounded-lg border px-3 py-2" value={locality}
                maxLength={80} onChange={(event) => setLocality(event.target.value)} />
            </label>
            <label className="block text-sm">New phone (leave blank to keep current)
              <input className="mt-1 w-full rounded-lg border px-3 py-2" value={phone}
                maxLength={20} onChange={(event) => setPhone(event.target.value)} />
            </label>
            <div className="flex gap-2">
              <Button size="sm" onClick={() => void save()} disabled={saving || !name.trim()}>Save details</Button>
              <Button size="sm" variant="secondary" onClick={() => setEditing(false)} disabled={saving}>Cancel</Button>
            </div>
          </div>
        )}
      </Card>
      <Card className="p-4">
        <p className="text-sm text-slate-500">{balanceLabel(statement.closing_paise)}</p>
        <p className="text-xl font-semibold">{formatINR(Math.abs(statement.closing_paise))}</p>
      </Card>
      {statement.entries.length === 0 ? (
        <EmptyState icon="📒" title="No ledger activity for this firm" />
      ) : statement.entries.map((entry, index) => (
        <Link key={`${entry.transaction_id}-${index}`} to={`/transactions/${entry.transaction_id}`} className="block">
        <Card className="flex justify-between gap-3 p-4">
          <div>
            <p className="font-medium">{entry.txn_no} · {entry.kind}</p>
            <p className="text-xs text-slate-500">{entry.entry_type} · {entry.confirmed_at.slice(0, 10)}</p>
          </div>
          <div className="text-right text-sm">
            <p>{entry.amount_signed < 0 ? '−' : '+'}{formatINR(Math.abs(entry.amount_signed))}</p>
            <p className="text-xs text-slate-500">{balanceLabel(entry.running_balance_paise)} {formatINR(Math.abs(entry.running_balance_paise))}</p>
          </div>
        </Card>
        </Link>
      ))}
    </div>
  );
}
