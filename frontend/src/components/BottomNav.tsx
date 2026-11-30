/**
 * Bottom navigation bar for the PWA shell.
 */
import { NavLink } from 'react-router-dom';
import { Home, BookOpen, Package, History, Settings, ChartNoAxesCombined } from 'lucide-react';

const NAV = [
  { to: '/',          icon: Home,      label: 'Home' },
  { to: '/balances',  icon: BookOpen,  label: 'Ledger' },
  { to: '/inventory', icon: Package,   label: 'Stock' },
  { to: '/history',   icon: History,   label: 'History' },
  { to: '/reports',   icon: ChartNoAxesCombined, label: 'Reports' },
  { to: '/settings',  icon: Settings,  label: 'Settings' },
];

export function BottomNav() {
  return (
    <nav className="fixed bottom-0 left-0 right-0 z-40 border-t border-slate-200 bg-white/95 backdrop-blur supports-[backdrop-filter]:bg-white/80"
      style={{ paddingBottom: 'env(safe-area-inset-bottom)' }}>
      <ul className="mx-auto flex max-w-lg items-center justify-around">
        {NAV.map(({ to, icon: Icon, label }) => (
          <li key={to} className="flex-1">
            <NavLink
              to={to}
              end={to === '/'}
              className={({ isActive }) =>
                `flex flex-col items-center gap-0.5 py-2.5 text-xs font-medium transition-colors
                ${isActive ? 'text-teal-600' : 'text-slate-500 hover:text-slate-800'}`
              }
            >
              <Icon size={22} strokeWidth={1.75} />
              <span>{label}</span>
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}
