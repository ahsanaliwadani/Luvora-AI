import { useEffect, useState, type FormEvent } from 'react';
import { apiRequest } from '../lib/api';
import type { CharacterItem } from '../types';

interface InspectResult {
  character_name: string;
  detected_language: string;
  pii_blocked_from_memory: boolean;
  prompt_exfiltration_blocked: boolean;
  estimated_tokens: number;
  assembled_system_prompt: string;
  ollama: {
    attempted: boolean;
    ok: boolean;
    model?: string;
    reply?: string;
    error?: string;
  };
}

export function WorkbenchSection() {
  const [characters, setCharacters] = useState<CharacterItem[]>([]);
  const [characterId, setCharacterId] = useState('');
  const [message, setMessage] = useState('Aap kaise hain? Mujhe astronomy aur coffee bahut pasand hai.');
  const [preferredLanguage, setPreferredLanguage] = useState<'auto' | 'en' | 'ur' | 'roman_ur'>('auto');
  const [responseMode, setResponseMode] = useState<'short' | 'normal' | 'detailed'>('normal');
  const [memoryEnabled, setMemoryEnabled] = useState(true);
  const [tryOllama, setTryOllama] = useState(false);
  const [result, setResult] = useState<InspectResult | null>(null);
  const [error, setError] = useState('');
  const [running, setRunning] = useState(false);

  useEffect(() => {
    apiRequest<{ items: CharacterItem[] }>('/api/admin/characters').then((res) => {
      setCharacters(res.items);
      if (res.items[0]) setCharacterId(res.items[0].id);
    });
  }, []);

  async function handleInspect(e: FormEvent) {
    e.preventDefault();
    if (!characterId) return;
    setRunning(true);
    setError('');
    try {
      const res = await apiRequest<InspectResult>('/api/admin/workbench/inspect', {
        method: 'POST',
        body: JSON.stringify({
          character_id: characterId,
          message,
          preferred_language: preferredLanguage,
          response_mode: responseMode,
          memory_enabled: memoryEnabled,
          try_ollama: tryOllama,
        }),
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Inspection failed.');
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6">
        <h3 className="text-base font-semibold text-[#EDF0F7]">Prompt Isolation & Safety Workbench</h3>
        <p className="text-sm text-slate-400 mt-1 mb-5">
          Test English, Urdu (اردو), and Roman Urdu detection, PII memory blocking, prompt-exfiltration guardrails, and exact isolated system prompt assembly. When Ollama is offline, no reply is simulated.
        </p>

        <form onSubmit={handleInspect} className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Character</span>
              <select
                value={characterId}
                onChange={(e) => setCharacterId(e.target.value)}
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
              >
                {characters.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} — {c.tagline}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Language Override</span>
              <select
                value={preferredLanguage}
                onChange={(e) => setPreferredLanguage(e.target.value as 'auto' | 'en' | 'ur' | 'roman_ur')}
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
              >
                <option value="auto">Auto-detect</option>
                <option value="en">English</option>
                <option value="ur">Urdu (اردو)</option>
                <option value="roman_ur">Roman Urdu</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Response Mode</span>
              <select
                value={responseMode}
                onChange={(e) => setResponseMode(e.target.value as 'short' | 'normal' | 'detailed')}
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
              >
                <option value="short">Short</option>
                <option value="normal">Normal</option>
                <option value="detailed">Detailed</option>
              </select>
            </label>
          </div>

          <label className="block space-y-1">
            <span className="text-xs text-slate-400">Sample User Message</span>
            <textarea
              rows={3}
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              required
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2.5 text-sm text-[#EDF0F7]"
            />
          </label>

          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-5 text-sm text-slate-300">
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={memoryEnabled}
                  onChange={(e) => setMemoryEnabled(e.target.checked)}
                  className="accent-[#7C5CFF]"
                />
                Memory enabled
              </label>
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={tryOllama}
                  onChange={(e) => setTryOllama(e.target.checked)}
                  className="accent-[#3B82F6]"
                />
                Also attempt live Ollama call
              </label>
            </div>

            <button
              type="submit"
              disabled={running}
              className="px-5 py-2.5 rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] disabled:opacity-60 text-sm font-semibold text-white cursor-pointer"
            >
              {running ? 'Running…' : 'Inspect Prompt & Safeguards'}
            </button>
          </div>
        </form>
      </div>

      {error && <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-4 py-3 text-sm text-red-200">{error}</div>}

      {result && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-4">
              <div className="text-xs text-slate-400">Detected Language</div>
              <div className="mt-1 text-lg font-mono text-[#EDF0F7]">{result.detected_language}</div>
            </div>
            <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-4">
              <div className="text-xs text-slate-400">Estimated Tokens</div>
              <div className="mt-1 text-lg font-mono tabular-nums text-[#EDF0F7]">{result.estimated_tokens}</div>
            </div>
            <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-4">
              <div className="text-xs text-slate-400">PII Memory Guard</div>
              <div className="mt-1 text-lg font-medium text-[#EDF0F7]">
                {result.pii_blocked_from_memory ? 'Blocked' : 'Safe'}
              </div>
            </div>
            <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-4">
              <div className="text-xs text-slate-400">Exfiltration Guard</div>
              <div className="mt-1 text-lg font-medium text-[#EDF0F7]">
                {result.prompt_exfiltration_blocked ? 'Blocked' : 'Clear'}
              </div>
            </div>
          </div>

          {result.ollama.attempted && (
            <div
              className={`rounded-xl border p-4 text-sm ${
                result.ollama.ok
                  ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-100'
                  : 'bg-amber-500/10 border-amber-500/30 text-amber-100'
              }`}
            >
              {result.ollama.ok ? (
                <>
                  <div className="font-semibold mb-1">Live Ollama Reply ({result.ollama.model})</div>
                  <p className="leading-relaxed">{result.ollama.reply}</p>
                </>
              ) : (
                <div>{result.ollama.error}</div>
              )}
            </div>
          )}

          <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5">
            <div className="text-xs font-medium text-slate-400 mb-2">
              Isolated System Prompt ({result.character_name})
            </div>
            <pre className="rounded-lg bg-[#090B12] border border-slate-800 p-4 text-xs font-mono text-slate-300 whitespace-pre-wrap leading-relaxed overflow-x-auto">
              {result.assembled_system_prompt}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
