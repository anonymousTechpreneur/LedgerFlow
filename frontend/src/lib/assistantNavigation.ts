import { useNavigate } from 'react-router-dom';
import { useAuth } from './auth';
import type { UtteranceResult } from './api';

const ROUTES = {
  HOME: '/',
  BALANCES: '/balances',
  INVENTORY: '/inventory',
  HISTORY: '/history',
  REPORTS: '/reports',
  SETTINGS: '/settings',
} as const;

export function useAssistantNavigation() {
  const navigate = useNavigate();
  const { setAuth } = useAuth();

  return (navigation: UtteranceResult['navigation']) => {
    if (!navigation) return false;
    const route = ROUTES[navigation.destination];
    if (!route) throw new Error('The server returned an unsupported destination.');
    if (navigation.party_id && navigation.destination !== 'BALANCES') {
      throw new Error('The server returned an invalid party destination.');
    }
    if (navigation.product_id && (navigation.destination !== 'INVENTORY' || navigation.party_id)) {
      throw new Error('The server returned an invalid product destination.');
    }
    if (navigation.firm_id) setAuth({ activeFirmId: navigation.firm_id });
    navigate(navigation.party_id ? `/balances/${encodeURIComponent(navigation.party_id)}`
      : navigation.product_id ? `/inventory/${encodeURIComponent(navigation.product_id)}` : route);
    return true;
  };
}
