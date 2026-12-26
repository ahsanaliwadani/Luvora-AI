import { useEffect, useMemo, useState } from 'react';
import { Search } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { apiRequest } from '../lib/api';
import type { AnalyticsData } from '../types';

export function AnalyticsSection({ refreshKey }: { refreshKey: number }) {
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [auditQuery, setAuditQuery] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    apiRequest<AnalyticsData>('/api/admin/analytics')
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load analytics.'));
  }, [refreshKey]);

  const filteredLogs = useMemo(() => {
    if (!data) return [];
    const q = auditQuery.trim().toLowerCase();
    if (!q) return data.audit_logs;
    return data.audit_logs.filter(
      (log) =>
        log.action.toLowerCase().includes(q) ||
        (log.target_type || '').toLowerCase().includes(q) ||
        (log.details || '').toLowerCase().includes(q)
    );
  }, [data, auditQuery]);

  if (error) {
    return <div className="rounded-xl bg-red-500/10 border border-red-500/30 p-5 text-sm text-red-200">{error}</div>;
  }
  if (!data) {
    return <div className="h-[260px] rounded-xl bg-[#0F1320] border border-slate-800 animate-pulse" />;
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5">
          <div className="text-xs text-slate-400">Daily Active Users</div>
          <div className="mt-2 text-3xl font-semibold tabular-nums">{data.dau}</div>
        </div>
        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5">
          <div className="text-xs text-slate-400">Weekly Active Users</div>
          <div className="mt-2 text-3xl font-semibold tabular-nums">{data.wau}</div>
        </div>
        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5">
          <div className="text-xs text-slate-400">Monthly Active Users</div>
          <div className="mt-2 text-3xl font-semibold tabular-nums">{data.mau}</div>
        </div>
        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5">
          <div className="text-xs text-slate-400">Avg Model Latency</div>
          <div className="mt-2 text-3xl font-semibold tabular-nums">
            {data.avg_latency_ms !== null ? `${data.avg_latency_ms} ms` : '—'}
          </div>
        </div>
      </div>

      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6">
        <h3 className="text-base font-semibold text-[#EDF0F7] mb-1">Messages per Character</h3>
        <p className="text-xs text-slate-400 mb-4">Live count from SQLite (0 until Telegram users start chatting)</p>
        <div className="h-[240px] w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.messages_per_character} margin={{ top: 10, right: 20, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.08)" vertical={false} />
              <XAxis dataKey="character" tick={{ fill: '#CBD5E1', fontSize: 12 }} />
              <YAxis allowDecimals={false} tick={{ fill: '#94A3B8', fontSize: 11 }} />
              <Tooltip
                contentStyle={{ backgroundColor: '#151A2B', border: '1px solid rgba(148,163,184,0.2)', borderRadius: 8, fontSize: 12 }}
              />
              <Bar dataKey="count" fill="#3B82F6" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-800/70 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-[#EDF0F7]">Recent Security & Admin Audit Log</h3>
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={auditQuery}
              onChange={(e) => setAuditQuery(e.target.value)}
              placeholder="Filter action, target, details…"
              className="pl-8 pr-3 py-1.5 w-64 rounded-lg bg-[#151A2B] border border-slate-800 text-xs text-[#EDF0F7] placeholder:text-slate-500 focus:outline-none focus:ring-1 focus:ring-[#7C5CFF]"
            />
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-[#151A2B]/60 text-xs text-slate-400">
              <tr>
                <th className="text-left font-medium px-4 py-2.5">Action</th>
                <th className="text-left font-medium px-4 py-2.5">Target</th>
                <th className="text-left font-medium px-4 py-2.5">Details</th>
                <th className="text-right font-medium px-4 py-2.5">Timestamp (UTC)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {filteredLogs.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                    {auditQuery.trim() ? `No audit events match "${auditQuery}".` : 'No audit events recorded yet.'}
                  </td>
                </tr>
              ) : (
                filteredLogs.map((log) => (
                  <tr key={log.id}>
                    <td className="px-4 py-2.5 font-mono text-xs text-[#A78BFA]">{log.action}</td>
                    <td className="px-4 py-2.5 text-xs text-slate-300">{log.target_type || '—'}</td>
                    <td className="px-4 py-2.5 font-mono text-xs text-slate-400 max-w-xs truncate">{log.details}</td>
                    <td className="px-4 py-2.5 text-right font-mono text-xs tabular-nums text-slate-400">
                      {log.created_at.replace('T', ' ').slice(0, 19)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
