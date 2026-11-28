/**
 * Root application shell: auth guard, routing, bottom nav.
 */
import { useState, useEffect } from 'react';
import { Routes, Route, Navigate, useNavigate } from 'react-router-dom';
import { AuthContext, type AuthState, loadAuthFromStorage, saveAuthToStorage, clearAuthStorage } from '../lib/auth';
import { initSync } from '../lib/sync';
import { BottomNav } from '../components/BottomNav';
import { LoginPage } from '../pages/Login';
import { HomePage } from '../pages/Home';
import { BalancesPage } from '../pages/Balances';
import { InventoryPage } from '../pages/Inventory';
import { HistoryPage } from '../pages/History';
import { SettingsPage } from '../pages/Settings';

function RequireAuth({ children }: { children: React.ReactNode }) {
  const auth = loadAuthFromStorage();
  if (!auth.loggedIn) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

export function App() {
  const [auth, setAuthState] = useState<AuthState>(loadAuthFromStorage);

  // Start offline sync on mount
  useEffect(() => { initSync(); }, []);

  const setAuth = (partial: Partial<AuthState>) => {
    setAuthState((prev) => {
      const next = { ...prev, ...partial };
      saveAuthToStorage(next);
      return next;
    });
  };

  const clearAuth = () => {
    clearAuthStorage();
    setAuthState({ loggedIn: false, username: null, businessId: null, activeFirmId: null });
  };

  return (
    <AuthContext.Provider value={{ ...auth, setAuth, clearAuth }}>
      <div className="mx-auto max-w-[720px] px-4">
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/" element={<RequireAuth><HomePage /></RequireAuth>} />
          <Route path="/balances" element={<RequireAuth><BalancesPage /></RequireAuth>} />
          <Route path="/inventory" element={<RequireAuth><InventoryPage /></RequireAuth>} />
          <Route path="/history" element={<RequireAuth><HistoryPage /></RequireAuth>} />
          <Route path="/settings" element={<RequireAuth><SettingsPage /></RequireAuth>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </div>
      {auth.loggedIn && <BottomNav />}
    </AuthContext.Provider>
  );
}
