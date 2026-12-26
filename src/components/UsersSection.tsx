import { useEffect, useState, type FormEvent } from 'react';
import { Brain, Download, Plus, Search, Trash2, X } from 'lucide-react';
import { apiRequest } from '../lib/api';
import type { MemoryItem, UserItem } from '../types';

export function UsersSection({ refreshKey }: { refreshKey: number }) {
  const [users, setUsers] = useState<UserItem[]>([]);
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [showAdd, setShowAdd] = useState(false);

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkBusy, setBulkBusy] = useState(false);

  const [displayName, setDisplayName] = useState('');
  const [tgId, setTgId] = useState('');
  const [tgUsername, setTgUsername] = useState('');
  const [planCode, setPlanCode] = useState<'free' | 'premium' | 'admin'>('free');

  const [creditTarget, setCreditTarget] = useState<UserItem | null>(null);
  const [creditAmount, setCreditAmount] = useState('50');
  const [creditReason, setCreditReason] = useState('');

  const [memoryUser, setMemoryUser] = useState<UserItem | null>(null);
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [memoryLoading, setMemoryLoading] = useState(false);
  const [memoryError, setMemoryError] = useState('');
  const [memCategory, setMemCategory] = useState<MemoryItem['category']>('interest');
  const [memKey, setMemKey] = useState('');
  const [memValue, setMemValue] = useState('');

  async function loadUsers() {
    setLoading(true);
    setError('');
    try {
      const qs = new URLSearchParams({ q: query, status: statusFilter });
      const res = await apiRequest<{ items: UserItem[] }>(`/api/admin/users?${qs.toString()}`);
      setUsers(res.items);
      setSelectedIds((prev) => prev.filter((id) => res.items.some((u) => u.id === id)));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load users.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadUsers();
  }, [refreshKey, statusFilter]);

  async function loadMemories(user: UserItem) {
    setMemoryUser(user);
    setMemoryLoading(true);
    setMemoryError('');
    try {
      const res = await apiRequest<{ items: MemoryItem[] }>(`/api/admin/users/${user.id}/memories`);
      setMemories(res.items);
    } catch (err) {
      setMemoryError(err instanceof Error ? err.message : 'Could not load memories.');
    } finally {
      setMemoryLoading(false);
    }
  }

  async function handleAddMemory(e: FormEvent) {
    e.preventDefault();
    if (!memoryUser) return;
    setMemoryError('');
    try {
      await apiRequest(`/api/admin/users/${memoryUser.id}/memories`, {
        method: 'POST',
        body: JSON.stringify({
          category: memCategory,
          memory_key: memKey.trim(),
          memory_value: memValue.trim(),
        }),
      });
      setMemKey('');
      setMemValue('');
      await loadMemories(memoryUser);
      await loadUsers();
    } catch (err) {
      setMemoryError(err instanceof Error ? err.message : 'Could not save memory item.');
    }
  }

  async function handleDeleteMemory(memId: string) {
    if (!memoryUser) return;
    setMemoryError('');
    try {
      await apiRequest(`/api/admin/users/${memoryUser.id}/memories/${memId}`, { method: 'DELETE' });
      await loadMemories(memoryUser);
      await loadUsers();
    } catch (err) {
      setMemoryError(err instanceof Error ? err.message : 'Could not delete memory item.');
    }
  }

  async function handleAddUser(e: FormEvent) {
    e.preventDefault();
    setError('');
    try {
      await apiRequest('/api/admin/users', {
        method: 'POST',
        body: JSON.stringify({
          display_name: displayName.trim(),
          telegram_user_id: Number(tgId),
          telegram_username: tgUsername.trim().replace(/^@/, ''),
          plan_code: planCode,
        }),
      });
      setDisplayName('');
      setTgId('');
      setTgUsername('');
      setShowAdd(false);
      await loadUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not register user.');
    }
  }

  async function toggleBlock(user: UserItem) {
    const nextStatus = user.status === 'blocked' ? 'active' : 'blocked';
    await apiRequest(`/api/admin/users/${user.id}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status: nextStatus, reason: 'Admin console action' }),
    });
    await loadUsers();
  }

  async function assignPlan(user: UserItem, nextPlan: 'free' | 'premium' | 'admin') {
    await apiRequest(`/api/admin/users/${user.id}/plan`, {
      method: 'POST',
      body: JSON.stringify({ plan_code: nextPlan, days: 30 }),
    });
    await loadUsers();
  }

  async function handleBulkAction(action: 'block' | 'unblock' | 'plan_free' | 'plan_premium' | 'delete') {
    if (selectedIds.length === 0) return;
    setBulkBusy(true);
    setError('');
    setNotice('');
    try {
      const res = await apiRequest<{ ok: boolean; affected: number }>('/api/admin/users/bulk-action', {
        method: 'POST',
        body: JSON.stringify({ user_ids: selectedIds, action }),
      });
      setNotice(`Bulk action "${action}" applied to ${res.affected} user(s).`);
      setSelectedIds([]);
      await loadUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Bulk action failed.');
    } finally {
      setBulkBusy(false);
    }
  }

  function toggleSelectAll() {
    if (users.length === 0) return;
    if (selectedIds.length === users.length) {
      setSelectedIds([]);
    } else {
      setSelectedIds(users.map((u) => u.id));
    }
  }

  function toggleSelectOne(id: string) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  async function handleCreditSubmit(e: FormEvent) {
    e.preventDefault();
    if (!creditTarget) return;
    setError('');
    try {
      await apiRequest(`/api/admin/users/${creditTarget.id}/credits`, {
        method: 'POST',
        body: JSON.stringify({
          amount: Number(creditAmount),
          reason: creditReason.trim(),
          tx_type: 'admin_adjust',
        }),
      });
      setCreditTarget(null);
      setCreditReason('');
      await loadUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Credit adjustment failed.');
    }
  }

  async function handleExport(user: UserItem) {
    const data = await apiRequest<Record<string, unknown>>(`/api/admin/users/${user.id}/export`);
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `luvora-user-${user.telegram_user_id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function handleDelete(user: UserItem) {
    await apiRequest(`/api/admin/users/${user.id}`, { method: 'DELETE' });
    if (memoryUser?.id === user.id) {
      setMemoryUser(null);
    }
    await loadUsers();
  }

  const allSelected = users.length > 0 && selectedIds.length === users.length;

  return (
    <div className="space-y-5">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative">
            <Search className="w-4 h-4 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && loadUsers()}
              placeholder="Search name, @username, or ID"
              className="pl-9 pr-3 py-2 w-64 rounded-lg bg-[#0F1320] border border-slate-800 text-sm text-[#EDF0F7] placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[#7C5CFF]"
            />
          </div>
          <div className="flex items-center gap-1 p-1 bg-[#0F1320] border border-slate-800 rounded-lg">
            {(['all', 'active', 'blocked'] as const).map((s) => (
              <button
                key={s}
                onClick={() => setStatusFilter(s)}
                className={`px-3 py-1.5 rounded-md text-xs font-medium capitalize transition-colors cursor-pointer ${
                  statusFilter === s ? 'bg-[#7C5CFF]/25 text-[#EDF0F7]' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {s}
              </button>
            ))}
          </div>
        </div>

        <button
          onClick={() => setShowAdd((v) => !v)}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] text-sm font-semibold text-white whitespace-nowrap shrink-0 cursor-pointer"
        >
          <Plus className="w-4 h-4" />
          Register Test User
        </button>
      </div>

      {notice && <div className="rounded-lg bg-emerald-500/10 border border-emerald-500/30 px-4 py-3 text-sm text-emerald-200">{notice}</div>}
      {error && <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-4 py-3 text-sm text-red-200">{error}</div>}

      {selectedIds.length > 0 && (
        <div className="rounded-xl bg-[#151A2B] border border-[#7C5CFF]/40 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="text-xs font-medium text-[#EDF0F7] tabular-nums">
            {selectedIds.length} user(s) selected
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              disabled={bulkBusy}
              onClick={() => handleBulkAction('unblock')}
              className="px-3 py-1.5 rounded-md bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 disabled:opacity-50 cursor-pointer"
            >
              Unblock
            </button>
            <button
              disabled={bulkBusy}
              onClick={() => handleBulkAction('block')}
              className="px-3 py-1.5 rounded-md bg-slate-800 hover:bg-slate-700 text-xs text-amber-200 disabled:opacity-50 cursor-pointer"
            >
              Block
            </button>
            <button
              disabled={bulkBusy}
              onClick={() => handleBulkAction('plan_free')}
              className="px-3 py-1.5 rounded-md bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 disabled:opacity-50 cursor-pointer"
            >
              Set Free
            </button>
            <button
              disabled={bulkBusy}
              onClick={() => handleBulkAction('plan_premium')}
              className="px-3 py-1.5 rounded-md bg-[#3B82F6]/25 hover:bg-[#3B82F6]/40 text-xs text-blue-200 disabled:opacity-50 cursor-pointer"
            >
              Set Premium
            </button>
            <button
              disabled={bulkBusy}
              onClick={() => handleBulkAction('delete')}
              className="px-3 py-1.5 rounded-md bg-red-500/20 hover:bg-red-500/35 text-xs text-red-200 disabled:opacity-50 cursor-pointer"
            >
              Delete
            </button>
          </div>
        </div>
      )}

      {showAdd && (
        <form onSubmit={handleAddUser} className="rounded-xl bg-[#0F1320] border border-slate-800 p-5 grid grid-cols-1 md:grid-cols-4 gap-3">
          <input
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            placeholder="Display name"
            required
            className="rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
          />
          <input
            type="number"
            value={tgId}
            onChange={(e) => setTgId(e.target.value)}
            placeholder="Telegram ID (e.g. 5510293)"
            required
            className="rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7] tabular-nums"
          />
          <input
            value={tgUsername}
            onChange={(e) => setTgUsername(e.target.value)}
            placeholder="@username (optional)"
            className="rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
          />
          <div className="flex items-center gap-2">
            <select
              value={planCode}
              onChange={(e) => setPlanCode(e.target.value as 'free' | 'premium' | 'admin')}
              className="rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7] flex-1"
            >
              <option value="free">Free</option>
              <option value="premium">Premium</option>
              <option value="admin">Admin</option>
            </select>
            <button type="submit" className="px-4 py-2 rounded-lg bg-[#3B82F6] hover:bg-blue-500 text-sm font-semibold text-white cursor-pointer">
              Save
            </button>
          </div>
        </form>
      )}

      {creditTarget && (
        <form onSubmit={handleCreditSubmit} className="rounded-xl bg-[#0F1320] border border-[#7C5CFF]/40 p-5 flex flex-col md:flex-row gap-3 md:items-end">
          <div className="flex-1">
            <div className="text-xs text-slate-400 mb-1">Adjust credits for {creditTarget.display_name} (current: {creditTarget.credit_balance})</div>
            <input
              value={creditReason}
              onChange={(e) => setCreditReason(e.target.value)}
              placeholder="Audit reason (required, min 3 chars)"
              required
              minLength={3}
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
            />
          </div>
          <input
            type="number"
            value={creditAmount}
            onChange={(e) => setCreditAmount(e.target.value)}
            required
            className="w-32 rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7] tabular-nums"
          />
          <div className="flex gap-2">
            <button type="submit" className="px-4 py-2 rounded-lg bg-[#7C5CFF] text-sm font-semibold text-white cursor-pointer">Apply</button>
            <button type="button" onClick={() => setCreditTarget(null)} className="px-3 py-2 rounded-lg border border-slate-700 text-sm text-slate-300 cursor-pointer">Cancel</button>
          </div>
        </form>
      )}

      {memoryUser && (
        <div className="rounded-xl bg-[#0F1320] border border-[#3B82F6]/40 p-5 space-y-4">
          <div className="flex items-center justify-between gap-4">
            <div>
              <h3 className="text-sm font-semibold text-[#EDF0F7]">
                Isolated Memory Inspector — {memoryUser.display_name}
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Sensitive PII (emails, phones, IDs, passwords) is automatically blocked by the backend filter.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setMemoryUser(null)}
              className="text-slate-400 hover:text-white cursor-pointer"
              aria-label="Close memory inspector"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {memoryError && (
            <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-3 py-2 text-xs text-red-200">
              {memoryError}
            </div>
          )}

          <form onSubmit={handleAddMemory} className="grid grid-cols-1 md:grid-cols-12 gap-2.5">
            <select
              value={memCategory}
              onChange={(e) => setMemCategory(e.target.value as MemoryItem['category'])}
              className="md:col-span-3 rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-xs text-[#EDF0F7]"
            >
              <option value="interest">interest</option>
              <option value="topic">topic</option>
              <option value="style">style</option>
              <option value="language">language</option>
              <option value="nickname">nickname</option>
              <option value="character_pref">character_pref</option>
            </select>
            <input
              value={memKey}
              onChange={(e) => setMemKey(e.target.value)}
              placeholder="Key (e.g. fav_hobby)"
              required
              minLength={2}
              className="md:col-span-3 rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-xs text-[#EDF0F7]"
            />
            <input
              value={memValue}
              onChange={(e) => setMemValue(e.target.value)}
              placeholder="Value (safe preference only)"
              required
              className="md:col-span-4 rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-xs text-[#EDF0F7]"
            />
            <button
              type="submit"
              className="md:col-span-2 px-3 py-2 rounded-lg bg-[#3B82F6] hover:bg-blue-500 text-xs font-semibold text-white cursor-pointer"
            >
              Add Memory
            </button>
          </form>

          {memoryLoading ? (
            <div className="text-xs text-slate-400 py-3">Loading memory entries…</div>
          ) : memories.length === 0 ? (
            <div className="text-xs text-slate-500 py-3">No saved preferences for this user yet.</div>
          ) : (
            <div className="divide-y divide-slate-800/70 rounded-lg border border-slate-800/70 overflow-hidden">
              {memories.map((m) => (
                <div key={m.id} className="px-3.5 py-2.5 flex items-center justify-between gap-4 bg-[#151A2B]/40">
                  <div className="min-w-0">
                    <div className="text-xs text-[#EDF0F7] font-mono">
                      <span className="text-blue-300">{m.category}</span> · {m.memory_key}
                    </div>
                    <div className="text-xs text-slate-300 mt-0.5 break-words">{m.memory_value}</div>
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    <span className="text-[11px] text-slate-500">{m.character_name || m.source}</span>
                    <button
                      type="button"
                      onClick={() => handleDeleteMemory(m.id)}
                      className="text-slate-400 hover:text-red-300 cursor-pointer"
                      title="Delete memory entry"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-[#151A2B]/60 text-xs text-slate-400">
              <tr>
                <th className="w-10 px-4 py-3 text-left">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onChange={toggleSelectAll}
                    aria-label="Select all users"
                    className="rounded border-slate-600 bg-[#0F1320]"
                  />
                </th>
                <th className="text-left font-medium px-4 py-3">User</th>
                <th className="text-left font-medium px-4 py-3">Status</th>
                <th className="text-left font-medium px-4 py-3">Plan</th>
                <th className="text-left font-medium px-4 py-3">Character</th>
                <th className="text-right font-medium px-4 py-3">Messages</th>
                <th className="text-right font-medium px-4 py-3">Credits</th>
                <th className="text-right font-medium px-4 py-3">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {loading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-slate-400">Loading users…</td>
                </tr>
              ) : users.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center">
                    <p className="text-slate-300 font-medium">No registered Telegram users yet</p>
                    <p className="text-xs text-slate-500 mt-1">
                      Users register automatically via /start on Telegram, or register a test record above.
                    </p>
                  </td>
                </tr>
              ) : (
                users.map((u) => {
                  const checked = selectedIds.includes(u.id);
                  return (
                    <tr key={u.id} className="hover:bg-[#151A2B]/40">
                      <td className="px-4 py-3">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleSelectOne(u.id)}
                          aria-label={`Select ${u.display_name}`}
                          className="rounded border-slate-600 bg-[#0F1320]"
                        />
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-medium text-[#EDF0F7]">{u.display_name}</div>
                        <div className="text-xs text-slate-400 font-mono tabular-nums">
                          {u.telegram_username ? `@${u.telegram_username} · ` : ''}ID {u.telegram_user_id}
                        </div>
                      </td>
                      <td className="px-4 py-3 capitalize text-slate-300">{u.status}</td>
                      <td className="px-4 py-3">
                        <select
                          value={u.plan_code}
                          onChange={(e) => assignPlan(u, e.target.value as 'free' | 'premium' | 'admin')}
                          className="rounded bg-[#151A2B] border border-slate-800 px-2 py-1 text-xs text-slate-200"
                        >
                          <option value="free">Free</option>
                          <option value="premium">Premium</option>
                          <option value="admin">Admin</option>
                        </select>
                      </td>
                      <td className="px-4 py-3 text-slate-300">{u.character_name || '—'}</td>
                      <td className="px-4 py-3 text-right font-mono tabular-nums text-slate-300">{u.total_messages}</td>
                      <td className="px-4 py-3 text-right font-mono tabular-nums text-[#EDF0F7]">{u.credit_balance}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-2">
                          <button
                            onClick={() => loadMemories(u)}
                            title="Inspect user memories"
                            className="inline-flex items-center gap-1 text-xs text-[#A78BFA] hover:text-white whitespace-nowrap cursor-pointer tabular-nums"
                          >
                            <Brain className="w-3.5 h-3.5" />
                            Memory ({u.memory_count})
                          </button>
                          <button
                            onClick={() => setCreditTarget(u)}
                            className="text-xs text-blue-300 hover:text-blue-200 whitespace-nowrap cursor-pointer"
                          >
                            Credits
                          </button>
                          <button
                            onClick={() => toggleBlock(u)}
                            className="text-xs text-slate-300 hover:text-white whitespace-nowrap cursor-pointer"
                          >
                            {u.status === 'blocked' ? 'Unblock' : 'Block'}
                          </button>
                          <button
                            onClick={() => handleExport(u)}
                            title="Export user JSON"
                            className="p-1.5 rounded text-slate-400 hover:text-white cursor-pointer"
                          >
                            <Download className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDelete(u)}
                            title="Delete user"
                            className="p-1.5 rounded text-slate-400 hover:text-red-300 cursor-pointer"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
