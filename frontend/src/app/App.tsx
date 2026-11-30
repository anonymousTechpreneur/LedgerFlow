/**
 * Root application shell: auth guard, routing, bottom nav.
 */
import { useState, useEffect } from 'react';
import { Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { AuthContext, type AuthState, loadAuthFromStorage, saveAuthToStorage, clearAuthStorage } from '../lib/auth';
import { initSync } from '../lib/sync';
import { BottomNav } from '../components/BottomNav';
import { AssistantBar } from '../components/AssistantBar';
import { LoginPage } from '../pages/Login';
import { HomePage } from '../pages/Home';
import { BalancesPage } from '../pages/Balances';
import { PartyLedgerPage } from '../pages/PartyLedger';
import { InventoryPage } from '../pages/Inventory';
import { ProductDetailPage } from '../pages/ProductDetail';
import { HistoryPage } from '../pages/History';
import { TransactionDetailPage } from '../pages/TransactionDetail';
import { SettingsPage } from '../pages/Settings';
import { ReportsPage } from '../pages/Reports';

function RequireAuth({ children }: { children: React.ReactNode }) {
  const auth = loadAuthFromStorage();
  if (!auth.loggedIn) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

export function App() {
  const [auth, setAuthState] = useState<AuthState>(loadAuthFromStorage);
  const [syncError, setSyncError] = useState(false);
  const location = useLocation();

  // Start offline sync on mount
  useEffect(() => {
    const onSyncError = () => setSyncError(true);
    window.addEventListener('ledgerflow:sync-error', onSyncError);
    const cleanup = initSync();
    return () => {
      cleanup();
      window.removeEventListener('ledgerflow:sync-error', onSyncError);
    };
  }, []);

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
        {auth.loggedIn && syncError && (
          <div role="alert" className="my-3 rounded-lg bg-amber-100 p-3 text-sm text-amber-900">
            A saved request could not be synchronized. It has been kept on this device;
            check drafts and history before retrying.
          </div>
        )}
        {auth.loggedIn && location.pathname !== '/' && location.pathname !== '/login' && <AssistantBar />}
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/" element={<RequireAuth><HomePage /></RequireAuth>} />
          <Route path="/balances" element={<RequireAuth><BalancesPage /></RequireAuth>} />
          <Route path="/balances/:partyId" element={<RequireAuth><PartyLedgerPage /></RequireAuth>} />
          <Route path="/inventory" element={<RequireAuth><InventoryPage /></RequireAuth>} />
          <Route path="/inventory/:productId" element={<RequireAuth><ProductDetailPage /></RequireAuth>} />
          <Route path="/history" element={<RequireAuth><HistoryPage /></RequireAuth>} />
          <Route path="/reports" element={<RequireAuth><ReportsPage /></RequireAuth>} />
          <Route path="/transactions/:transactionId" element={<RequireAuth><TransactionDetailPage /></RequireAuth>} />
          <Route path="/settings" element={<RequireAuth><SettingsPage /></RequireAuth>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </div>
      {auth.loggedIn && <BottomNav />}
    </AuthContext.Provider>
  );
}
