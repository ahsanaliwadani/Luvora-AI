import { useEffect, useState, type FormEvent } from 'react';
import { Shield } from 'lucide-react';
import { apiRequest } from '../lib/api';
import type { ConversationMeta } from '../types';

interface ModMessage {
  role: string;
  content: string;
  language: string;
  inference_failed: number;
  created_at: string;
}

export function ConversationsSection({ refreshKey }: { refreshKey: number }) {
  const [items, setItems] = useState<ConversationMeta[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [targetId, setTargetId] = useState<string | null>(null);
  const [reason, setReason] = useState('');
  const [modMessages, setModMessages] = useState<ModMessage[] | null>(null);

  useEffect(() => {
    setLoading(true);
    apiRequest<{ items: ConversationMeta[] }>('/api/admin/conversations')
      .then((res) => setItems(res.items))
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load conversations.'))
      .finally(() => setLoading(false));
  }, [refreshKey]);

  async function handleModerationView(e: FormEvent) {
    e.preventDefault();
    if (!targetId) return;
    setError('');
    try {
      const res = await apiRequest<{ messages: ModMessage[] }>(`/api/admin/conversations/${targetId}/moderate-view`, {
        method: 'POST',
        body: JSON.stringify({ reason: reason.trim() }),
      });
      setModMessages(res.messages);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Moderation access denied.');
    }
  }

  return (
    <div className="space-y-5">
      <div className="rounded-xl bg-[#3B82F6]/10 border border-[#3B82F6]/30 p-4 flex items-start gap-3">
        <Shield className="w-5 h-5 text-blue-300 shrink-0 mt-0.5" />
        <p className="text-sm text-blue-100 leading-relaxed">
          Private conversation messages are hidden from administrators by default. Viewing a flagged thread requires a written moderation reason and writes a permanent audit log entry.
        </p>
      </div>

      {error && <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-4 py-3 text-sm text-red-200">{error}</div>}

      {targetId && (
        <form onSubmit={handleModerationView} className="rounded-xl bg-[#0F1320] border border-slate-700 p-5 space-y-3">
          <div className="text-sm font-semibold">Audited Moderation Access Request</div>
          <input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            required
            minLength={10}
            placeholder="State safety/moderation reason (minimum 10 characters)…"
            className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
          />
          <div className="flex gap-2">
            <button type="submit" className="px-4 py-2 rounded-lg bg-[#7C5CFF] text-sm font-semibold text-white cursor-pointer">
              View & Log Access
            </button>
            <button
              type="button"
              onClick={() => {
                setTargetId(null);
                setModMessages(null);
                setReason('');
              }}
              className="px-4 py-2 rounded-lg border border-slate-700 text-sm text-slate-300 cursor-pointer"
            >
              Close
            </button>
          </div>
          {modMessages && (
            <div className="mt-3 space-y-2 max-h-64 overflow-y-auto pt-3 border-t border-slate-800">
              {modMessages.map((m, idx) => (
                <div key={idx} className="text-xs leading-relaxed">
                  <span className="font-mono text-slate-400 mr-2">{m.role}:</span>
                  <span className="text-slate-200">{m.content}</span>
                </div>
              ))}
            </div>
          )}
        </form>
      )}

      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-[#151A2B]/60 text-xs text-slate-400">
              <tr>
                <th className="text-left font-medium px-4 py-3">Character</th>
                <th className="text-left font-medium px-4 py-3">Channel</th>
                <th className="text-left font-medium px-4 py-3">Language</th>
                <th className="text-right font-medium px-4 py-3">Messages</th>
                <th className="text-left font-medium px-4 py-3">Status</th>
                <th className="text-right font-medium px-4 py-3">Moderation</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {loading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-slate-400">Loading metadata…</td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center">
                    <p className="text-slate-300 font-medium">No conversations recorded yet</p>
                    <p className="text-xs text-slate-500 mt-1">
                      Metadata appears here once Telegram users begin chatting with characters.
                    </p>
                  </td>
                </tr>
              ) : (
                items.map((c) => (
                  <tr key={c.id} className="hover:bg-[#151A2B]/40">
                    <td className="px-4 py-3 font-medium text-[#EDF0F7]">{c.character_name || 'Deleted'}</td>
                    <td className="px-4 py-3 capitalize text-slate-300">{c.channel}</td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-300">{c.detected_language}</td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums text-slate-300">{c.message_count}</td>
                    <td className="px-4 py-3 text-slate-300">{c.is_flagged ? c.flag_reason || 'Flagged' : 'Normal'}</td>
                    <td className="px-4 py-3 text-right">
                      <button
                        onClick={() => setTargetId(c.id)}
                        className="text-xs text-[#A78BFA] hover:text-white cursor-pointer"
                      >
                        Request Access
                      </button>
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
