import { useEffect, useState } from 'react';
import {
  BarChart3,
  Bot,
  Cpu,
  CreditCard,
  Download,
  FolderGit2,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  RefreshCw,
  Settings,
  Shield,
  Users,
  X,
} from 'lucide-react';
import { AISettingsSection } from './components/AISettingsSection';
import { AnalyticsSection } from './components/AnalyticsSection';
import { AuthGate } from './components/AuthGate';
import { BillingSection } from './components/BillingSection';
import { CharactersSection } from './components/CharactersSection';
import { ConversationsSection } from './components/ConversationsSection';
import { OverviewSection } from './components/OverviewSection';
import { RepoExplorerSection } from './components/RepoExplorerSection';
import { SettingsSection } from './components/SettingsSection';
import { UsersSection } from './components/UsersSection';
import { WorkbenchSection } from './components/WorkbenchSection';
import { apiRequest, downloadRepoZip, setAuthToken } from './lib/api';
import type { AdminProfile, DashboardTab } from './types';

const NAV_ITEMS: Array<{ id: DashboardTab; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'users', label: 'Users', icon: Users },
  { id: 'characters', label: 'Characters', icon: Bot },
  { id: 'ai', label: 'AI Settings', icon: Cpu },
  { id: 'conversations', label: 'Conversations', icon: MessageSquare },
  { id: 'billing', label: 'Subscriptions', icon: CreditCard },
  { id: 'analytics', label: 'Analytics', icon: BarChart3 },
  { id: 'workbench', label: 'Workbench', icon: Shield },
  { id: 'repo', label: 'Source & Deploy', icon: FolderGit2 },
  { id: 'settings', label: 'System Settings', icon: Settings },
];

export default function App() {
  const [booting, setBooting] = useState(true);
  const [setupRequired, setSetupRequired] = useState(false);
  const [envOverride, setEnvOverride] = useState(false);
  const [admin, setAdmin] = useState<AdminProfile | null>(null);
  const [activeTab, setActiveTab] = useState<DashboardTab>('overview');
  const [refreshKey, setRefreshKey] = useState(0);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    apiRequest<{ setup_required: boolean; env_override: boolean }>('/api/auth/status')
      .then((res) => {
        setSetupRequired(res.setup_required);
        setEnvOverride(res.env_override);
      })
      .catch(() => {})
      .finally(() => setBooting(false));
  }, []);

  async function handleLogout() {
    await apiRequest('/api/auth/logout', { method: 'POST' }).catch(() => {});
    setAuthToken('');
    setAdmin(null);
    const status = await apiRequest<{ setup_required: boolean; env_override: boolean }>('/api/auth/status').catch(() => ({
      setup_required: false,
      env_override: false,
    }));
    setSetupRequired(status.setup_required);
    setEnvOverride(status.env_override);
  }

  if (booting) {
    return (
      <div className="min-h-screen bg-[#090B12] flex items-center justify-center text-sm text-slate-400">
        Loading Luvora AI console…
      </div>
    );
  }

  if (!admin) {
    return <AuthGate setupRequired={setupRequired} envOverride={envOverride} onAuthenticated={setAdmin} />;
  }

  const currentNav = NAV_ITEMS.find((i) => i.id === activeTab) || NAV_ITEMS[0];

  return (
    <div className="min-h-screen bg-[#090B12] text-[#EDF0F7] flex">
      {/* Mobile backdrop */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          onClick={() => setMobileNavOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed lg:sticky top-0 left-0 z-40 h-screen w-[248px] shrink-0 bg-[#0F1320] border-r border-slate-800/80 flex flex-col transition-transform duration-200 lg:translate-x-0 ${
          mobileNavOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="h-16 px-5 flex items-center justify-between border-b border-slate-800/70">
          <span className="font-display text-lg font-semibold tracking-tight whitespace-nowrap shrink-0">
            Luvora AI
          </span>
          <button
            onClick={() => setMobileNavOpen(false)}
            className="lg:hidden text-slate-400 hover:text-white cursor-pointer"
            aria-label="Close navigation"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                onClick={() => {
                  setActiveTab(item.id);
                  setMobileNavOpen(false);
                }}
                className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors whitespace-nowrap cursor-pointer ${
                  active
                    ? 'bg-[#7C5CFF]/18 text-[#EDF0F7]'
                    : 'text-slate-400 hover:text-slate-200 hover:bg-[#151A2B]'
                }`}
              >
                <Icon className={`w-4 h-4 shrink-0 ${active ? 'text-[#A78BFA]' : 'text-slate-500'}`} />
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-slate-800/70 space-y-3">
          <div className="px-1">
            <div className="text-sm font-medium text-[#EDF0F7] truncate">{admin.username}</div>
            <div className="text-xs text-slate-400 capitalize">{admin.role} · Self-hosted v1</div>
          </div>
          <button
            onClick={handleLogout}
            className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg border border-slate-700/80 hover:border-slate-500 text-xs font-medium text-slate-300 hover:text-white cursor-pointer transition-colors"
          >
            <LogOut className="w-3.5 h-3.5" />
            Sign Out
          </button>
        </div>
      </aside>

      {/* Main workspace */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="sticky top-0 z-20 h-16 px-4 sm:px-7 bg-[#090B12]/90 backdrop-blur border-b border-slate-800/80 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileNavOpen(true)}
              className="lg:hidden p-2 -ml-2 text-slate-400 hover:text-white cursor-pointer"
              aria-label="Open navigation"
            >
              <Menu className="w-5 h-5" />
            </button>
            <h1 className="text-base sm:text-lg font-semibold text-[#EDF0F7] truncate">{currentNav.label}</h1>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <button
              onClick={() => setRefreshKey((k) => k + 1)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-800 hover:border-slate-600 text-xs font-medium text-slate-300 hover:text-white whitespace-nowrap shrink-0 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Refresh
            </button>
            <button
              onClick={() => downloadRepoZip().catch(() => {})}
              className="hidden sm:inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] text-xs font-semibold text-white whitespace-nowrap shrink-0 cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              Download Package
            </button>
          </div>
        </header>

        <main className="flex-1 px-4 sm:px-7 py-6 max-w-[1400px] w-full mx-auto">
          {activeTab === 'overview' && <OverviewSection refreshKey={refreshKey} onNavigate={setActiveTab} />}
          {activeTab === 'users' && <UsersSection refreshKey={refreshKey} />}
          {activeTab === 'characters' && <CharactersSection refreshKey={refreshKey} />}
          {activeTab === 'ai' && <AISettingsSection refreshKey={refreshKey} />}
          {activeTab === 'conversations' && <ConversationsSection refreshKey={refreshKey} />}
          {activeTab === 'billing' && <BillingSection refreshKey={refreshKey} />}
          {activeTab === 'analytics' && <AnalyticsSection refreshKey={refreshKey} />}
          {activeTab === 'workbench' && <WorkbenchSection />}
          {activeTab === 'repo' && <RepoExplorerSection />}
          {activeTab === 'settings' && <SettingsSection />}
        </main>
      </div>
    </div>
  );
}
