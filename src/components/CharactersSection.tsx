import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Copy, Plus, Search, Sparkles, X } from 'lucide-react';
import { apiRequest } from '../lib/api';
import type { CharacterItem } from '../types';
import { AvatarGeneratorModal } from './AvatarGeneratorModal';

type FilterMode = 'all' | 'free' | 'premium' | 'disabled';

interface AvatarModalTarget {
  characterId?: string;
  name: string;
  slug: string;
  personality: string;
  currentAvatarUrl: string;
  fromForm: boolean;
}

export function CharactersSection({ refreshKey }: { refreshKey: number }) {
  const [characters, setCharacters] = useState<CharacterItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [filterMode, setFilterMode] = useState<FilterMode>('all');
  const [editing, setEditing] = useState<CharacterItem | null>(null);
  const [creating, setCreating] = useState(false);
  const [avatarTarget, setAvatarTarget] = useState<AvatarModalTarget | null>(null);

  const [form, setForm] = useState({
    slug: '',
    name: '',
    tagline: '',
    avatar_url: '',
    description: '',
    personality: '',
    speaking_style: '',
    interests: '',
    system_instructions: '',
    welcome_message: '',
    tier: 'free' as 'free' | 'premium',
  });

  async function loadCharacters() {
    setLoading(true);
    setError('');
    try {
      const res = await apiRequest<{ items: CharacterItem[] }>('/api/admin/characters');
      setCharacters(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load characters.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadCharacters();
  }, [refreshKey]);

  const filteredCharacters = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return characters.filter((c) => {
      if (filterMode === 'free' && c.tier !== 'free') return false;
      if (filterMode === 'premium' && c.tier !== 'premium') return false;
      if (filterMode === 'disabled' && c.is_enabled !== 0) return false;
      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        c.slug.toLowerCase().includes(q) ||
        c.tagline.toLowerCase().includes(q) ||
        c.interests.toLowerCase().includes(q)
      );
    });
  }, [characters, searchQuery, filterMode]);

  function openCreate() {
    setEditing(null);
    setForm({
      slug: '',
      name: '',
      tagline: '',
      avatar_url: '',
      description: '',
      personality: '',
      speaking_style: '',
      interests: '',
      system_instructions: 'Be warm, helpful, and always identify honestly as a fictional AI character on Luvora AI.',
      welcome_message: "Hi! I'm a fictional AI companion character on Luvora AI. What would you like to talk about today?",
      tier: 'free',
    });
    setCreating(true);
  }

  function openEdit(c: CharacterItem) {
    setCreating(false);
    setEditing(c);
    setForm({
      slug: c.slug,
      name: c.name,
      tagline: c.tagline,
      avatar_url: c.avatar_url || '',
      description: c.description,
      personality: c.personality,
      speaking_style: c.speaking_style,
      interests: c.interests,
      system_instructions: c.system_instructions,
      welcome_message: c.welcome_message,
      tier: c.tier,
    });
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setError('');
    try {
      if (editing) {
        await apiRequest(`/api/admin/characters/${editing.id}`, {
          method: 'PATCH',
          body: JSON.stringify({
            name: form.name,
            tagline: form.tagline,
            description: form.description,
            personality: form.personality,
            speaking_style: form.speaking_style,
            interests: form.interests,
            system_instructions: form.system_instructions,
            welcome_message: form.welcome_message,
            tier: form.tier,
          }),
        });
      } else {
        await apiRequest('/api/admin/characters', {
          method: 'POST',
          body: JSON.stringify(form),
        });
      }
      setEditing(null);
      setCreating(false);
      await loadCharacters();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save character.');
    }
  }

  async function toggleEnabled(c: CharacterItem) {
    await apiRequest(`/api/admin/characters/${c.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ is_enabled: c.is_enabled === 0 }),
    });
    await loadCharacters();
  }

  async function duplicateChar(c: CharacterItem) {
    setError('');
    try {
      await apiRequest(`/api/admin/characters/${c.id}/duplicate`, { method: 'POST' });
      await loadCharacters();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not duplicate character.');
    }
  }

  async function deleteChar(c: CharacterItem) {
    await apiRequest(`/api/admin/characters/${c.id}`, { method: 'DELETE' });
    setEditing(null);
    await loadCharacters();
  }

  function handleAvatarApplied(avatarUrl: string) {
    if (avatarTarget?.fromForm) {
      setForm((prev) => ({ ...prev, avatar_url: avatarUrl }));
    }
    if (editing && avatarTarget?.characterId === editing.id) {
      setEditing({ ...editing, avatar_url: avatarUrl });
    }
    if (avatarTarget?.characterId) {
      void loadCharacters();
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative">
            <Search className="w-4 h-4 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search name, slug, or interests"
              className="pl-9 pr-3 py-2 w-64 rounded-lg bg-[#0F1320] border border-slate-800 text-sm text-[#EDF0F7] placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[#7C5CFF]"
            />
          </div>
          <div className="flex items-center gap-1 p-1 bg-[#0F1320] border border-slate-800 rounded-lg">
            {(['all', 'free', 'premium', 'disabled'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setFilterMode(mode)}
                className={`px-3 py-1.5 rounded-md text-xs font-medium capitalize transition-colors cursor-pointer ${
                  filterMode === mode ? 'bg-[#7C5CFF]/25 text-[#EDF0F7]' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {mode}
              </button>
            ))}
          </div>
        </div>
        <button
          onClick={openCreate}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] text-sm font-semibold text-white whitespace-nowrap shrink-0 cursor-pointer"
        >
          <Plus className="w-4 h-4" />
          New Character
        </button>
      </div>

      {error && <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-4 py-3 text-sm text-red-200">{error}</div>}

      {(creating || editing) && (
        <form onSubmit={handleSave} className="rounded-xl bg-[#0F1320] border border-[#7C5CFF]/40 p-6 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold">{editing ? `Edit ${editing.name}` : 'Create Character'}</h3>
            <button
              type="button"
              onClick={() => {
                setCreating(false);
                setEditing(null);
              }}
              className="text-slate-400 hover:text-white cursor-pointer"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center gap-4 p-4 rounded-lg bg-[#151A2B]/70 border border-slate-800/80">
            <div className="w-16 h-16 rounded-xl overflow-hidden bg-gradient-to-br from-[#7C5CFF]/25 to-[#3B82F6]/20 shrink-0 flex items-center justify-center text-lg font-semibold text-slate-200">
              {form.avatar_url ? (
                <img
                  src={form.avatar_url}
                  alt={`${form.name || 'Character'} preview`}
                  referrerPolicy="no-referrer"
                  className="w-full h-full object-cover"
                />
              ) : (
                (form.name || 'AI').slice(0, 2).toUpperCase()
              )}
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-sm font-medium text-[#EDF0F7]">Character Profile Avatar</div>
              <p className="text-xs text-slate-400 mt-0.5">
                Generate a distinct AI portrait or instant vector emblem icon for Telegram menus and cards.
              </p>
            </div>
            <button
              type="button"
              onClick={() =>
                setAvatarTarget({
                  characterId: editing?.id,
                  name: form.name || 'Companion',
                  slug: form.slug || 'companion',
                  personality: form.personality,
                  currentAvatarUrl: form.avatar_url,
                  fromForm: true,
                })
              }
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-[#3B82F6]/20 border border-[#3B82F6]/40 hover:bg-[#3B82F6]/30 text-xs font-semibold text-blue-200 whitespace-nowrap shrink-0 cursor-pointer"
            >
              <Sparkles className="w-3.5 h-3.5" />
              Generate Avatar
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Slug (lowercase id)</span>
              <input
                value={form.slug}
                onChange={(e) => setForm({ ...form, slug: e.target.value.toLowerCase().replace(/[^a-z0-9_-]/g, '') })}
                disabled={Boolean(editing)}
                required
                placeholder="nova"
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7] disabled:opacity-50"
              />
            </label>
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Display Name</span>
              <input
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                required
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
              />
            </label>
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Tier</span>
              <select
                value={form.tier}
                onChange={(e) => setForm({ ...form, tier: e.target.value as 'free' | 'premium' })}
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
              >
                <option value="free">Free</option>
                <option value="premium">Premium</option>
              </select>
            </label>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Tagline</span>
              <input
                value={form.tagline}
                onChange={(e) => setForm({ ...form, tagline: e.target.value })}
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
              />
            </label>
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Interests (comma-separated)</span>
              <input
                value={form.interests}
                onChange={(e) => setForm({ ...form, interests: e.target.value })}
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
              />
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-xs text-slate-400">Description</span>
            <textarea
              rows={2}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
            />
          </label>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Personality</span>
              <textarea
                rows={2}
                value={form.personality}
                onChange={(e) => setForm({ ...form, personality: e.target.value })}
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
              />
            </label>
            <label className="space-y-1">
              <span className="text-xs text-slate-400">Speaking Style</span>
              <textarea
                rows={2}
                value={form.speaking_style}
                onChange={(e) => setForm({ ...form, speaking_style: e.target.value })}
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
              />
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-xs text-slate-400">System Instructions (isolated per character)</span>
            <textarea
              rows={3}
              required
              value={form.system_instructions}
              onChange={(e) => setForm({ ...form, system_instructions: e.target.value })}
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-slate-400">Welcome Message</span>
            <textarea
              rows={2}
              required
              value={form.welcome_message}
              onChange={(e) => setForm({ ...form, welcome_message: e.target.value })}
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
            />
          </label>
          <div className="flex items-center justify-between pt-2">
            <div>
              {editing && (
                <button
                  type="button"
                  onClick={() => deleteChar(editing)}
                  className="text-sm text-red-300 hover:text-red-200 cursor-pointer"
                >
                  Delete Character
                </button>
              )}
            </div>
            <div className="flex gap-3">
              <button
                type="button"
                onClick={() => {
                  setCreating(false);
                  setEditing(null);
                }}
                className="px-4 py-2 rounded-lg border border-slate-700 text-sm text-slate-300 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-5 py-2 rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] text-sm font-semibold text-white cursor-pointer"
              >
                Save Character
              </button>
            </div>
          </div>
        </form>
      )}

      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-[220px] rounded-xl bg-[#0F1320] border border-slate-800 animate-pulse" />
          ))}
        </div>
      ) : filteredCharacters.length === 0 ? (
        <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-10 text-center text-sm text-slate-400">
          No characters match the current search or filter.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          {filteredCharacters.map((c) => (
            <div key={c.id} className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-5 flex flex-col justify-between gap-4">
              <div>
                <div className="flex items-start gap-4">
                  <div className="w-16 h-16 rounded-xl overflow-hidden bg-gradient-to-br from-[#7C5CFF]/25 to-[#3B82F6]/20 shrink-0 flex items-center justify-center text-lg font-semibold text-slate-200">
                    {c.avatar_url ? (
                      <img
                        src={c.avatar_url}
                        alt={`${c.name} companion portrait`}
                        referrerPolicy="no-referrer"
                        className="w-full h-full object-cover"
                      />
                    ) : (
                      c.name.slice(0, 2).toUpperCase()
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <h3 className="text-base font-semibold text-[#EDF0F7] truncate">{c.name}</h3>
                    <div className="text-xs text-slate-400 mt-0.5">{c.tagline}</div>
                    <div className="text-xs text-slate-500 mt-1.5">
                      {c.tier === 'premium' ? 'Premium tier' : 'Free tier'} · {c.is_enabled ? 'Enabled' : 'Disabled'}
                    </div>
                  </div>
                </div>
                <p className="mt-4 text-sm text-slate-300 leading-relaxed">{c.description}</p>
              </div>
              <div className="flex items-center justify-between gap-2 pt-3 border-t border-slate-800/70">
                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    onClick={() => openEdit(c)}
                    className="text-xs font-medium text-[#A78BFA] hover:text-white cursor-pointer"
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setAvatarTarget({
                        characterId: c.id,
                        name: c.name,
                        slug: c.slug,
                        personality: c.personality,
                        currentAvatarUrl: c.avatar_url || '',
                        fromForm: false,
                      })
                    }
                    className="inline-flex items-center gap-1 text-xs font-medium text-blue-300 hover:text-white cursor-pointer"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    Generate Avatar
                  </button>
                </div>
                <div className="flex items-center gap-3">
                  <button
                    type="button"
                    onClick={() => duplicateChar(c)}
                    title="Duplicate character"
                    className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-slate-200 cursor-pointer"
                  >
                    <Copy className="w-3.5 h-3.5" />
                    Duplicate
                  </button>
                  <button
                    type="button"
                    onClick={() => toggleEnabled(c)}
                    className="text-xs text-slate-400 hover:text-slate-200 cursor-pointer"
                  >
                    {c.is_enabled ? 'Disable' : 'Enable'}
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {avatarTarget && (
        <AvatarGeneratorModal
          characterId={avatarTarget.characterId}
          name={avatarTarget.name}
          slug={avatarTarget.slug}
          personality={avatarTarget.personality}
          currentAvatarUrl={avatarTarget.currentAvatarUrl}
          onClose={() => setAvatarTarget(null)}
          onApplied={handleAvatarApplied}
        />
      )}
    </div>
  );
}
