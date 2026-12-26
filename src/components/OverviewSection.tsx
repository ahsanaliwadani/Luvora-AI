import { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { apiRequest } from '../lib/api';
import type { DashboardTab, OverviewData } from '../types';

interface OverviewSectionProps {
  refreshKey: number;
  onNavigate: (tab: DashboardTab) => void;
}

export function OverviewSection({ refreshKey, onNavigate }: OverviewSectionProps) {
  const [data, setData] = useState<OverviewData | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    apiRequest<OverviewData>('/api/admin/overview')
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load overview.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [refreshKey]);

  if (loading) {
    return (
      <div className="space-y-5">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-[108px] rounded-xl bg-[#0F1320] border border-slate-800/70 animate-pulse" />
          ))}
        </div>
        <div className="h-[260px] rounded-xl bg-[#0F1320] border border-slate-800/70 animate-pulse" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="rounded-xl bg-red-500/10 border border-red-500/30 p-5 text-sm text-red-200">
        {error || 'Overview data unavailable.'}
      </div>
    );
  }

  const ramBudgetChart = [
    { name: 'OS & Nginx', mb: 450, color: '#64748B' },
    { name: 'Luvora App', mb: 320, color: '#3B82F6' },
    { name: 'Qwen2.5 3B Q4', mb: 2800, color: '#7C5CFF' },
    { name: 'Free Headroom', mb: 2574, color: '#334155' },
  ];

  const hostMemChart = [
    { name: 'Used', mb: data.resources.ram_used_mb, color: '#7C5CFF' },
    { name: 'Available', mb: data.resources.ram_available_mb, color: '#3B82F6' },
  ];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5">
          <div className="text-xs font-medium text-slate-400">Registered Users</div>
          <div className="mt-2 text-3xl font-semibold tabular-nums text-[#EDF0F7]">{data.total_users}</div>
          <div className="mt-1.5 text-xs text-slate-400 tabular-nums">{data.active_users_24h} active in last 24h</div>
        </div>

        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5">
          <div className="text-xs font-medium text-slate-400">Messages Stored</div>
          <div className="mt-2 text-3xl font-semibold tabular-nums text-[#EDF0F7]">{data.total_messages}</div>
          <div className="mt-1.5 text-xs text-slate-400 tabular-nums">{data.today_messages} today · SQLite WAL</div>
        </div>

        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5">
          <div className="text-xs font-medium text-slate-400">Local AI Engine</div>
          <div className="mt-2 text-3xl font-semibold text-[#EDF0F7]">
            {data.ai.ollama_reachable ? 'Online' : 'Offline'}
          </div>
          <div className="mt-1.5 text-xs text-slate-400 truncate">
            {data.ai.ollama_reachable ? `${data.ai.installed_models.length} model(s) installed` : 'Ollama unreachable on host'}
          </div>
        </div>

        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5">
          <div className="text-xs font-medium text-slate-400">Live Host Memory</div>
          <div className="mt-2 text-3xl font-semibold tabular-nums text-[#EDF0F7]">{data.resources.ram_percent}%</div>
          <div className="mt-1.5 text-xs text-slate-400 tabular-nums">
            {data.resources.ram_used_mb} / {data.resources.ram_total_mb} MB · {data.resources.arch}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-stretch">
        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6 flex flex-col">
          <div className="flex items-baseline justify-between gap-4 mb-4">
            <div>
              <h3 className="text-base font-semibold text-[#EDF0F7]">Target ARM64 6 GB RAM Budget</h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Planned allocation for Oracle Cloud Ubuntu 24.04 (1 OCPU, 6144 MB)
              </p>
            </div>
            <span className="text-xs font-mono tabular-nums text-slate-400 shrink-0">qwen2.5:3b q4</span>
          </div>
          <div className="h-[220px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={ramBudgetChart} layout="vertical" margin={{ left: 10, right: 20, top: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.08)" horizontal={false} />
                <XAxis type="number" tick={{ fill: '#94A3B8', fontSize: 11 }} unit=" MB" />
                <YAxis type="category" dataKey="name" width={104} tick={{ fill: '#CBD5E1', fontSize: 12 }} />
                <Tooltip
                  contentStyle={{ backgroundColor: '#151A2B', border: '1px solid rgba(148,163,184,0.2)', borderRadius: 8, fontSize: 12 }}
                  formatter={(v: unknown) => [`${v} MB`, 'Estimated RAM']}
                />
                <Bar dataKey="mb" radius={[0, 4, 4, 0]}>
                  {ramBudgetChart.map((entry) => (
                    <Cell key={entry.name} fill={entry.color} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6 flex flex-col justify-between">
          <div>
            <h3 className="text-base font-semibold text-[#EDF0F7]">Service Status</h3>
            <p className="text-xs text-slate-400 mt-0.5 mb-5">
              Verified readings from this host container — no simulated metrics
            </p>
            <dl className="divide-y divide-slate-800/70 text-sm">
              <div className="py-2.5 flex items-center justify-between gap-4">
                <dt className="text-slate-400">Database</dt>
                <dd className="font-mono text-xs text-emerald-300">Healthy · SQLite WAL</dd>
              </div>
              <div className="py-2.5 flex items-center justify-between gap-4">
                <dt className="text-slate-400">Enabled Characters</dt>
                <dd className="font-mono text-xs tabular-nums text-[#EDF0F7]">{data.enabled_characters} active</dd>
              </div>
              <div className="py-2.5 flex items-center justify-between gap-4">
                <dt className="text-slate-400">CPU Load (1m)</dt>
                <dd className="font-mono text-xs tabular-nums text-[#EDF0F7]">
                  {data.resources.load_1m} ({data.resources.cpu_count} cores · {data.resources.cpu_percent}%)
                </dd>
              </div>
              <div className="py-2.5 flex items-center justify-between gap-4">
                <dt className="text-slate-400">Telegram Mode</dt>
                <dd className="font-mono text-xs text-[#EDF0F7]">
                  {data.telegram_mode} · {data.telegram_configured ? 'token set' : 'token pending on VPS'}
                </dd>
              </div>
              <div className="py-2.5 flex items-center justify-between gap-4">
                <dt className="text-slate-400">Ollama Endpoint</dt>
                <dd className="font-mono text-xs text-amber-300 truncate max-w-[260px]">
                  {data.ai.ollama_reachable ? data.ai.active_host : 'Offline (expected until deployed)'}
                </dd>
              </div>
            </dl>
          </div>

          <div className="mt-5 h-[56px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={hostMemChart} layout="vertical" margin={{ left: 0, right: 0, top: 0, bottom: 0 }}>
                <XAxis type="number" hide domain={[0, data.resources.ram_total_mb]} />
                <YAxis type="category" dataKey="name" width={68} tick={{ fill: '#94A3B8', fontSize: 11 }} />
                <Tooltip
                  contentStyle={{ backgroundColor: '#151A2B', border: '1px solid rgba(148,163,184,0.2)', borderRadius: 8, fontSize: 12 }}
                  formatter={(v: unknown) => [`${v} MB`, 'Host Memory']}
                />
                <Bar dataKey="mb" radius={[0, 4, 4, 0]}>
                  {hostMemChart.map((entry) => (
                    <Cell key={entry.name} fill={entry.color} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <h3 className="text-base font-semibold text-[#EDF0F7]">Deployable Python Backend Included</h3>
          <p className="text-sm text-slate-400 mt-1 max-w-2xl">
            The complete ARM64 FastAPI, SQLAlchemy, Alembic, Telegram Bot, Ollama engine, systemd, Nginx, Docker Compose, and shell script suite lives in <span className="font-mono text-xs text-slate-200">luvora-ai/</span>.
          </p>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          <button
            onClick={() => onNavigate('workbench')}
            className="px-4 py-2 rounded-lg border border-slate-700 hover:border-slate-500 text-sm font-medium text-slate-200 whitespace-nowrap cursor-pointer transition-colors"
          >
            Open Prompt Workbench
          </button>
          <button
            onClick={() => onNavigate('repo')}
            className="px-4 py-2 rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] text-sm font-semibold text-white whitespace-nowrap cursor-pointer transition-colors"
          >
            Inspect Source Files
          </button>
        </div>
      </div>
    </div>
  );
}
