/** Login page */
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { login, listFirms } from '../lib/api';
import { useAuth } from '../lib/auth';
import { Button, Card, AlertBar, Spinner } from '../components/ui';

export function LoginPage() {
  const navigate = useNavigate();
  const { setAuth } = useAuth();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleLogin = async () => {
    if (!username.trim() || !password) return;
    setLoading(true);
    setError(null);
    try {
      const data = await login(username.trim(), password);
      const firms = await listFirms().catch(() => []);
      setAuth({
        loggedIn: true,
        username: data.user?.username ?? username,
        businessId: data.business?.id ?? null,
        activeFirmId: firms[0]?.id ?? null,
      });
      navigate('/', { replace: true });
    } catch {
      setError('Invalid username or password.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 p-4">
      <Card className="w-full max-w-sm p-8 space-y-6">
        <div>
          <h1 className="text-2xl font-bold text-teal-600">LedgerFlow</h1>
          <p className="mt-1 text-sm text-slate-500">Voice-first business management</p>
        </div>

        {error && <AlertBar level="error" text={error} />}

        <div className="space-y-4">
          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700">Username</label>
            <input
              autoFocus
              type="text"
              className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm
                focus:outline-none focus:ring-2 focus:ring-teal-500"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') void handleLogin(); }}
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
              onKeyDown={(e) => { if (e.key === 'Enter') void handleLogin(); }}
              placeholder="••••••••"
            />
          </div>
          <Button className="w-full" disabled={loading || !username || !password} onClick={() => void handleLogin()}>
            {loading ? <Spinner size={18} /> : 'Sign in'}
          </Button>
        </div>

        <p className="text-center text-xs text-slate-400">
          Demo: <code>demo / demo1234</code>
        </p>
      </Card>
    </div>
  );
}
