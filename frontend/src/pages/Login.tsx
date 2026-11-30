/** Login page */
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { login, listFirms, setupOwner } from '../lib/api';
import { useAuth } from '../lib/auth';
import { Button, Card, AlertBar, Spinner } from '../components/ui';

export function LoginPage() {
  const navigate = useNavigate();
  const { setAuth } = useAuth();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [businessName, setBusinessName] = useState('');
  const [setup, setSetup] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleLogin = async () => {
    if (!username.trim() || !password) return;
    setLoading(true);
    setError(null);
    try {
      const data = await login(username.trim(), password);
      const firms = await listFirms();
      setAuth({
        loggedIn: true,
        username: data.user?.username ?? username,
        businessId: data.business?.id ?? null,
        activeFirmId: firms[0]?.id ?? null,
      });
      navigate('/', { replace: true });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Sign-in could not be completed.');
    } finally {
      setLoading(false);
    }
  };

  const handleSetup = async () => {
    if (!businessName.trim() || username.trim().length < 2 || password.length < 6) return;
    setLoading(true);
    setError(null);
    try {
      const data = await setupOwner(businessName.trim(), username.trim(), password);
      setAuth({
        loggedIn: true, username: data.user.username, businessId: data.business.id, activeFirmId: null,
      });
      navigate('/settings', { replace: true });
    } catch (failure) {
      setError(failure instanceof Error
        ? failure.message
        : 'Setup could not be completed. If it may have succeeded, try signing in.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 p-4">
      <Card className="w-full max-w-sm p-8 space-y-6">
        <div>
          <h1 className="text-2xl font-bold text-teal-600">LedgerFlow</h1>
          <p className="mt-1 text-sm text-slate-500">
            {setup ? 'Create the first business owner' : 'Voice-first business management'}
          </p>
        </div>

        {error && <AlertBar level="error" text={error} />}

        <div className="space-y-4">
          {setup && (
            <div>
              <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="business-name">
                Business name
              </label>
              <input
                id="business-name"
                className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                value={businessName}
                onChange={(e) => setBusinessName(e.target.value)}
              />
            </div>
          )}
          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">Username</label>
            <input
              autoFocus
              type="text"
              className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm
                focus:outline-none focus:ring-2 focus:ring-teal-500"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') void (setup ? handleSetup() : handleLogin()); }}
              placeholder="demo"
            />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">Password</label>
            <input
              type="password"
              className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm
                focus:outline-none focus:ring-2 focus:ring-teal-500"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') void (setup ? handleSetup() : handleLogin()); }}
              placeholder="••••••••"
            />
          </div>
          <Button
            className="w-full"
            disabled={loading || (setup
              ? !businessName.trim() || username.trim().length < 2 || password.length < 6
              : !username.trim() || !password)}
            onClick={() => void (setup ? handleSetup() : handleLogin())}
          >
            {loading ? <Spinner size={18} /> : setup ? 'Create owner' : 'Sign in'}
          </Button>
        </div>

        <button type="button" className="w-full text-center text-sm text-teal-700"
          disabled={loading} onClick={() => { setSetup(!setup); setError(null); }}>
          {setup ? 'Back to sign in' : 'First-time setup'}
        </button>
        {setup && <p className="text-center text-xs text-slate-500">
          Available only before the first owner is created and when setup is enabled.
        </p>}
        {!setup && <p className="text-center text-xs text-slate-400">
          Demo (if enabled): <code>demo / demo1234</code>
        </p>}
      </Card>
    </div>
  );
}
