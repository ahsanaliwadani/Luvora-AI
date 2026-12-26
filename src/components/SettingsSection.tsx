import { useEffect, useState, type FormEvent } from 'react';
import { Database, Download, RefreshCw } from 'lucide-react';
import { apiRequest, downloadBackup } from '../lib/api';
import type { BackupItem, DiagnosticsData } from '../types';

interface SystemSettingsState {
  telegram_mode: 'polling' | 'webhook';
  public_base_url: string;
  support_contact: string;
  backup_retention_days: number;
  log_level: 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR';
}

export function SettingsSection() {
  const [form, setForm] = useState<SystemSettingsState | null>(null);
  const [diagnostics, setDiagnostics] = useState<DiagnosticsData | null>(null);
  const [backups, setBackups] = useState<BackupItem[]>([]);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [diagLoading, setDiagLoading] = useState(false);
  const [creatingBackup, setCreatingBackup] = useState(false);

  async function loadDiagnostics() {
    setDiagLoading(true);
    try {
      const res = await apiRequest<DiagnosticsData>('/api/admin/diagnostics');
      setDiagnostics(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load diagnostics.');
    } finally {
      setDiagLoading(false);
    }
  }

  async function loadBackups() {
    try {
      const res = await apiRequest<{ items: BackupItem[] }>('/api/admin/backups');
      setBackups(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load backups.');
    }
  }

  useEffect(() => {
    apiRequest<{ settings: SystemSettingsState }>('/api/admin/settings')
      .then((res) => setForm(res.settings))
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load settings.'));
    void loadDiagnostics();
    void loadBackups();
  }, []);

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setSaving(true);
    setNotice('');
    setError('');
    try {
      await apiRequest('/api/admin/settings', {
        method: 'PATCH',
        body: JSON.stringify(form),
      });
      setNotice('System preferences saved.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save settings.');
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateBackup() {
    setCreatingBackup(true);
    setError('');
    setNotice('');
    try {
      const created = await apiRequest<BackupItem>('/api/admin/backups/create', { method: 'POST' });
      setNotice(`Snapshot created: ${created.name}`);
      await loadBackups();
      await loadDiagnostics();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create snapshot.');
    } finally {
      setCreatingBackup(false);
    }
  }

  async function handleDownloadBackup(name: string) {
    setError('');
    try {
      await downloadBackup(name);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Backup download failed.');
    }
  }

  if (!form) {
    return <div className="h-[220px] rounded-xl bg-[#0F1320] border border-slate-800 animate-pulse" />;
  }

  return (
    <div className="space-y-6">
      {notice && <div className="rounded-lg bg-emerald-500/10 border border-emerald-500/30 px-4 py-3 text-sm text-emerald-200">{notice}</div>}
      {error && <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-4 py-3 text-sm text-red-200">{error}</div>}

      <form onSubmit={handleSave} className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6 space-y-5">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <label className="space-y-1">
            <span className="text-xs text-slate-400">Telegram Mode</span>
            <select
              value={form.telegram_mode}
              onChange={(e) => setForm({ ...form, telegram_mode: e.target.value as 'polling' | 'webhook' })}
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
            >
              <option value="polling">Polling (local / no domain required)</option>
              <option value="webhook">Webhook (requires HTTPS domain)</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-xs text-slate-400">Public HTTPS Domain (for webhook mode)</span>
            <input
              value={form.public_base_url}
              onChange={(e) => setForm({ ...form, public_base_url: e.target.value })}
              placeholder="https://bot.example.com"
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm font-mono text-[#EDF0F7]"
            />
          </label>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <label className="space-y-1">
            <span className="text-xs text-slate-400">Support Contact</span>
            <input
              value={form.support_contact}
              onChange={(e) => setForm({ ...form, support_contact: e.target.value })}
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-slate-400">Backup Retention (days)</span>
            <input
              type="number"
              min="1"
              max="365"
              value={form.backup_retention_days}
              onChange={(e) => setForm({ ...form, backup_retention_days: Number(e.target.value) })}
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm tabular-nums text-[#EDF0F7]"
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-slate-400">Logging Level</span>
            <select
              value={form.log_level}
              onChange={(e) => setForm({ ...form, log_level: e.target.value as SystemSettingsState['log_level'] })}
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
            >
              <option value="DEBUG">DEBUG</option>
              <option value="INFO">INFO</option>
              <option value="WARNING">WARNING</option>
              <option value="ERROR">ERROR</option>
            </select>
          </label>
        </div>

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="px-5 py-2.5 rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] disabled:opacity-60 text-sm font-semibold text-white cursor-pointer"
          >
            {saving ? 'Saving…' : 'Save System Settings'}
          </button>
        </div>
      </form>

      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6 space-y-4">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h3 className="text-sm font-semibold text-[#EDF0F7]">System Diagnostics</h3>
            <p className="text-xs text-slate-400 mt-0.5">Live SQLite integrity, WAL mode, foreign keys, memory, and service checks.</p>
          </div>
          <button
            type="button"
            onClick={loadDiagnostics}
            disabled={diagLoading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-700 text-xs text-slate-200 hover:bg-[#151A2B] cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${diagLoading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>

        {diagnostics ? (
          <>
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
              {Object.entries(diagnostics.counts).map(([label, val]) => (
                <div key={label} className="rounded-lg bg-[#151A2B]/70 border border-slate-800/70 px-3 py-2.5">
                  <div className="text-[11px] text-slate-400 capitalize">{label.replace('_', ' ')}</div>
                  <div className="text-lg font-semibold tabular-nums text-[#EDF0F7] mt-0.5">{val}</div>
                </div>
              ))}
            </div>

            <div className="divide-y divide-slate-800/70 rounded-lg border border-slate-800/70 overflow-hidden">
              {diagnostics.checks.map((chk) => (
                <div key={chk.name} className="px-4 py-2.5 flex items-center justify-between gap-4 bg-[#151A2B]/35 text-xs">
                  <span className="text-slate-200 font-medium">{chk.name}</span>
                  <div className="flex items-center gap-3 text-right">
                    <span className="text-slate-400 font-mono">{chk.detail}</span>
                    <span
                      className={`font-semibold uppercase tracking-wide ${
                        chk.status === 'ok'
                          ? 'text-emerald-300'
                          : chk.status === 'warn'
                          ? 'text-amber-300'
                          : 'text-red-300'
                      }`}
                    >
                      {chk.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </>
        ) : (
          <div className="text-xs text-slate-400">Running diagnostic checks…</div>
        )}
      </div>

      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6 space-y-4">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h3 className="text-sm font-semibold text-[#EDF0F7]">SQLite Backups</h3>
            <p className="text-xs text-slate-400 mt-0.5">Atomic VACUUM INTO snapshots with SHA-256 verification checksums.</p>
          </div>
          <button
            type="button"
            onClick={handleCreateBackup}
            disabled={creatingBackup}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#3B82F6] hover:bg-blue-500 disabled:opacity-50 text-xs font-semibold text-white cursor-pointer"
          >
            <Database className="w-3.5 h-3.5" />
            {creatingBackup ? 'Creating…' : 'Create Snapshot'}
          </button>
        </div>

        {backups.length === 0 ? (
          <div className="text-xs text-slate-400 py-4 text-center rounded-lg border border-dashed border-slate-800">
            No snapshots created yet. Click Create Snapshot to store a verified SQLite backup.
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-800/70">
            <table className="w-full text-xs">
              <thead className="bg-[#151A2B]/60 text-slate-400">
                <tr>
                  <th className="text-left font-medium px-3.5 py-2.5">Snapshot File</th>
                  <th className="text-right font-medium px-3.5 py-2.5">Size</th>
                  <th className="text-left font-medium px-3.5 py-2.5">SHA-256</th>
                  <th className="text-right font-medium px-3.5 py-2.5">Download</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {backups.map((b) => (
                  <tr key={b.name}>
                    <td className="px-3.5 py-2.5 font-mono text-slate-200">{b.name}</td>
                    <td className="px-3.5 py-2.5 text-right font-mono tabular-nums text-slate-400">
                      {(b.size_bytes / 1024).toFixed(1)} KB
                    </td>
                    <td className="px-3.5 py-2.5 font-mono text-slate-500">{b.sha256.slice(0, 20)}…</td>
                    <td className="px-3.5 py-2.5 text-right">
                      <button
                        type="button"
                        onClick={() => handleDownloadBackup(b.name)}
                        className="inline-flex items-center gap-1 text-blue-300 hover:text-white cursor-pointer"
                      >
                        <Download className="w-3.5 h-3.5" />
                        Download
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6">
        <h3 className="text-sm font-semibold text-[#EDF0F7] mb-2">VPS Deployment Secrets</h3>
        <p className="text-sm text-slate-400 leading-relaxed">
          Bot tokens (<span className="font-mono text-xs text-slate-200">TELEGRAM_BOT_TOKEN</span>), webhook secrets (<span className="font-mono text-xs text-slate-200">WEBHOOK_SECRET_TOKEN</span>), and session keys (<span className="font-mono text-xs text-slate-200">SECRET_KEY</span>) are never stored in browser forms or Git. Generate and store them inside <span className="font-mono text-xs text-slate-200">./.env</span> right inside your cloned folder via <span className="font-mono text-xs text-slate-200">./ONE_CLICK_SETUP.sh</span>.
        </p>
      </div>
    </div>
  );
}
