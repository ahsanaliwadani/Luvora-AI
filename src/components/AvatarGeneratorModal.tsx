import { useRef, useState, type ChangeEvent } from 'react';
import { RefreshCw, Sparkles, Upload, Wand2, X } from 'lucide-react';
import { ApiError, apiRequest } from '../lib/api';

type Mode = 'ai' | 'emblem' | 'upload';
type StyleOption = 'editorial' | 'minimalist_icon' | 'watercolor' | 'soft_illustration' | 'graphic_emblem';
type PaletteOption = 'violet' | 'blue' | 'plum' | 'teal' | 'amber' | 'slate';
type MotifOption = 'orbital' | 'prism' | 'monogram' | 'waves';

interface AvatarGeneratorModalProps {
  characterId?: string;
  name: string;
  slug: string;
  personality: string;
  currentAvatarUrl?: string;
  onClose: () => void;
  onApplied: (avatarUrl: string) => void;
}

const STYLE_OPTIONS: Array<{ id: StyleOption; label: string }> = [
  { id: 'editorial', label: 'Editorial Portrait' },
  { id: 'minimalist_icon', label: 'Minimalist Icon' },
  { id: 'soft_illustration', label: 'Soft Illustration' },
  { id: 'watercolor', label: 'Watercolor' },
  { id: 'graphic_emblem', label: 'Graphic Emblem' },
];

const PALETTE_OPTIONS: Array<{ id: PaletteOption; label: string; swatch: string }> = [
  { id: 'violet', label: 'Violet', swatch: '#7C5CFF' },
  { id: 'blue', label: 'Blue', swatch: '#3B82F6' },
  { id: 'plum', label: 'Plum', swatch: '#9D4EDD' },
  { id: 'teal', label: 'Teal', swatch: '#14B8A6' },
  { id: 'amber', label: 'Amber', swatch: '#D97706' },
  { id: 'slate', label: 'Slate', swatch: '#64748B' },
];

const MOTIF_OPTIONS: Array<{ id: MotifOption; label: string }> = [
  { id: 'orbital', label: 'Orbital Rings' },
  { id: 'prism', label: 'Prism Geometry' },
  { id: 'monogram', label: 'Clean Monogram' },
  { id: 'waves', label: 'Layered Waves' },
];

export function AvatarGeneratorModal({
  characterId,
  name,
  slug,
  personality,
  currentAvatarUrl,
  onClose,
  onApplied,
}: AvatarGeneratorModalProps) {
  const [mode, setMode] = useState<Mode>('emblem');
  const [style, setStyle] = useState<StyleOption>('editorial');
  const [palette, setPalette] = useState<PaletteOption>('violet');
  const [motif, setMotif] = useState<MotifOption>('orbital');
  const [extraPrompt, setExtraPrompt] = useState('');
  const [salt, setSalt] = useState(() => Math.random().toString(36).slice(2, 8));

  const [previewUrl, setPreviewUrl] = useState(currentAvatarUrl || '');
  const [previewSource, setPreviewSource] = useState<'current' | 'ai' | 'emblem' | 'upload'>('current');
  const [generating, setGenerating] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState('');
  const [errorCode, setErrorCode] = useState<string | undefined>(undefined);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const validSlug = /^[a-z0-9_-]{2,48}$/.test(slug) ? slug : 'companion';
  const safeName = name.trim() || 'Companion';

  async function handleGenerate(targetMode: 'ai' | 'emblem' = mode === 'ai' ? 'ai' : 'emblem', nextSalt?: string) {
    setGenerating(true);
    setError('');
    setErrorCode(undefined);
    try {
      const res = await apiRequest<{ avatar_url: string; mode: 'ai' | 'emblem' }>(
        '/api/admin/characters/generate-avatar',
        {
          method: 'POST',
          body: JSON.stringify({
            character_id: characterId,
            name: safeName,
            slug: validSlug,
            personality: personality.slice(0, 1400),
            style,
            palette,
            motif,
            extra_prompt: extraPrompt.trim(),
            mode: targetMode,
            salt: nextSalt || salt,
            apply_immediately: false,
          }),
        }
      );
      setPreviewUrl(res.avatar_url);
      setPreviewSource(res.mode);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
        setErrorCode(err.code);
      } else {
        setError(err instanceof Error ? err.message : 'Avatar generation failed.');
      }
    } finally {
      setGenerating(false);
    }
  }

  function handleRandomize() {
    const next = Math.random().toString(36).slice(2, 8);
    setSalt(next);
    if (mode === 'emblem') {
      void handleGenerate('emblem', next);
    }
  }

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setError('');
    setErrorCode(undefined);
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
      setError('Please select a PNG, JPEG, or WebP image file.');
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      setError('Image must be 2 MB or smaller.');
      return;
    }
    if (!characterId) {
      setError('Save this character first before uploading a custom image file, or generate an AI Portrait / Emblem Icon now.');
      return;
    }
    const reader = new FileReader();
    reader.onload = async () => {
      const dataUrl = typeof reader.result === 'string' ? reader.result : '';
      if (!dataUrl) return;
      setGenerating(true);
      try {
        const res = await apiRequest<{ avatar_url: string }>(
          `/api/admin/characters/${characterId}/upload-avatar`,
          {
            method: 'POST',
            body: JSON.stringify({ data_url: dataUrl }),
          }
        );
        setPreviewUrl(res.avatar_url);
        setPreviewSource('upload');
        onApplied(res.avatar_url);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Upload failed.');
      } finally {
        setGenerating(false);
      }
    };
    reader.readAsDataURL(file);
  }

  async function handleApply() {
    if (!previewUrl) return;
    if (!characterId) {
      onApplied(previewUrl);
      onClose();
      return;
    }
    if (previewSource === 'upload' || previewSource === 'current') {
      onApplied(previewUrl);
      onClose();
      return;
    }
    setApplying(true);
    setError('');
    try {
      await apiRequest(`/api/admin/characters/${characterId}/avatar`, {
        method: 'PATCH',
        body: JSON.stringify({ avatar_url: previewUrl }),
      });
      onApplied(previewUrl);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not apply avatar.');
    } finally {
      setApplying(false);
    }
  }

  const canApply = Boolean(previewUrl) && !generating && !applying;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4" role="dialog" aria-modal="true" aria-label="Character Avatar Generator">
      <div className="w-full max-w-2xl rounded-xl bg-[#0F1320] border border-slate-700/80 overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-800/80 flex items-center justify-between gap-4">
          <div>
            <h3 className="text-base font-semibold text-[#EDF0F7]">Avatar Generator — {safeName}</h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Create a server-side AI portrait, an instant SVG emblem icon (no API key needed), or upload your own image.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/60 cursor-pointer"
            aria-label="Close avatar generator"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-6 grid grid-cols-1 md:grid-cols-12 gap-6">
          <div className="md:col-span-5 flex flex-col items-center gap-4">
            <div className="w-52 h-52 rounded-xl overflow-hidden bg-[#151A2B] border border-slate-800 flex items-center justify-center">
              {generating ? (
                <div className="text-xs text-slate-400 flex flex-col items-center gap-2">
                  <RefreshCw className="w-5 h-5 animate-spin text-[#7C5CFF]" />
                  <span>{mode === 'ai' ? 'Generating portrait…' : 'Building icon…'}</span>
                </div>
              ) : previewUrl ? (
                <img
                  src={previewUrl}
                  alt={`${safeName} avatar preview`}
                  referrerPolicy="no-referrer"
                  className="w-full h-full object-cover"
                />
              ) : (
                <span className="text-3xl font-semibold text-slate-500">
                  {safeName.slice(0, 2).toUpperCase()}
                </span>
              )}
            </div>
            <div className="text-xs text-slate-400 text-center font-mono truncate w-full">
              {previewSource === 'ai' && 'Generated AI portrait'}
              {previewSource === 'emblem' && 'Instant SVG emblem'}
              {previewSource === 'upload' && 'Uploaded custom image'}
              {previewSource === 'current' && (previewUrl ? 'Current avatar' : 'No avatar selected yet')}
            </div>
            <button
              type="button"
              onClick={handleApply}
              disabled={!canApply}
              className="w-full px-4 py-2.5 rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] disabled:opacity-45 text-sm font-semibold text-white cursor-pointer"
            >
              {applying ? 'Applying…' : characterId ? 'Apply to Character' : 'Use This Avatar'}
            </button>
          </div>

          <div className="md:col-span-7 space-y-4">
            <div className="flex items-center gap-1 p-1 bg-[#151A2B] border border-slate-800 rounded-lg">
              {([
                { id: 'emblem', label: 'Instant Emblem' },
                { id: 'upload', label: 'Upload' },
                { id: 'ai', label: 'AI Portrait' },
              ] as const).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => {
                    setMode(tab.id);
                    setError('');
                    setErrorCode(undefined);
                  }}
                  className={`flex-1 px-3 py-1.5 rounded-md text-xs font-medium transition-colors cursor-pointer ${
                    mode === tab.id ? 'bg-[#7C5CFF]/25 text-[#EDF0F7]' : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {error && (
              <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-3.5 py-2.5 text-xs text-red-200 space-y-2">
                <p>{error}</p>
                {(errorCode === 'missing_api_key' || errorCode === 'quota_exhausted') && (
                  <button
                    type="button"
                    onClick={() => {
                      setMode('emblem');
                      void handleGenerate('emblem');
                    }}
                    className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#EDF0F7] underline cursor-pointer"
                  >
                    <Wand2 className="w-3.5 h-3.5" />
                    Generate Instant Emblem Icon instead
                  </button>
                )}
              </div>
            )}

            {mode === 'ai' && (
              <div className="space-y-3.5">
                <label className="block space-y-1">
                  <span className="text-xs text-slate-400">Art Style</span>
                  <select
                    value={style}
                    onChange={(e) => setStyle(e.target.value as StyleOption)}
                    className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
                  >
                    {STYLE_OPTIONS.map((opt) => (
                      <option key={opt.id} value={opt.id}>{opt.label}</option>
                    ))}
                  </select>
                </label>

                <div className="space-y-1.5">
                  <span className="text-xs text-slate-400">Color Palette</span>
                  <div className="grid grid-cols-3 gap-2">
                    {PALETTE_OPTIONS.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => setPalette(p.id)}
                        className={`flex items-center gap-2 px-2.5 py-1.5 rounded-lg border text-xs cursor-pointer ${
                          palette === p.id
                            ? 'border-[#7C5CFF] bg-[#7C5CFF]/15 text-[#EDF0F7]'
                            : 'border-slate-800 bg-[#151A2B] text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        <span className="w-3 h-3 rounded-sm shrink-0" style={{ backgroundColor: p.swatch }} />
                        <span>{p.label}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <label className="block space-y-1">
                  <span className="text-xs text-slate-400">Extra Visual Details (optional)</span>
                  <input
                    value={extraPrompt}
                    onChange={(e) => setExtraPrompt(e.target.value)}
                    placeholder="e.g. glasses, warm scarf, starry background"
                    maxLength={400}
                    className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7] placeholder:text-slate-500"
                  />
                </label>

                <button
                  type="button"
                  onClick={() => handleGenerate('ai')}
                  disabled={generating}
                  className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-[#3B82F6] hover:bg-blue-500 disabled:opacity-50 text-sm font-semibold text-white cursor-pointer"
                >
                  <Sparkles className="w-4 h-4" />
                  {generating ? 'Generating…' : 'Generate AI Portrait'}
                </button>
              </div>
            )}

            {mode === 'emblem' && (
              <div className="space-y-3.5">
                <p className="text-xs text-slate-400 leading-relaxed">
                  Deterministic vector profile icons generated locally on the server — zero API key, instant output, crisp on Telegram.
                </p>

                <div className="space-y-1.5">
                  <span className="text-xs text-slate-400">Palette</span>
                  <div className="grid grid-cols-3 gap-2">
                    {PALETTE_OPTIONS.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => setPalette(p.id)}
                        className={`flex items-center gap-2 px-2.5 py-1.5 rounded-lg border text-xs cursor-pointer ${
                          palette === p.id
                            ? 'border-[#7C5CFF] bg-[#7C5CFF]/15 text-[#EDF0F7]'
                            : 'border-slate-800 bg-[#151A2B] text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        <span className="w-3 h-3 rounded-sm shrink-0" style={{ backgroundColor: p.swatch }} />
                        <span>{p.label}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <label className="block space-y-1">
                  <span className="text-xs text-slate-400">Geometric Motif</span>
                  <select
                    value={motif}
                    onChange={(e) => setMotif(e.target.value as MotifOption)}
                    className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3 py-2 text-sm text-[#EDF0F7]"
                  >
                    {MOTIF_OPTIONS.map((m) => (
                      <option key={m.id} value={m.id}>{m.label}</option>
                    ))}
                  </select>
                </label>

                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => handleGenerate('emblem')}
                    disabled={generating}
                    className="flex-1 inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-[#3B82F6] hover:bg-blue-500 disabled:opacity-50 text-sm font-semibold text-white cursor-pointer"
                  >
                    <Wand2 className="w-4 h-4" />
                    {generating ? 'Building…' : 'Generate Icon'}
                  </button>
                  <button
                    type="button"
                    onClick={handleRandomize}
                    disabled={generating}
                    title="Randomize variation"
                    className="px-3.5 py-2.5 rounded-lg border border-slate-700 text-slate-300 hover:text-white hover:bg-[#151A2B] cursor-pointer"
                  >
                    <RefreshCw className="w-4 h-4" />
                  </button>
                </div>
              </div>
            )}

            {mode === 'upload' && (
              <div className="space-y-3">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={handleFileChange}
                  className="hidden"
                />
                <div className="rounded-xl border border-dashed border-slate-700 bg-[#151A2B]/60 p-6 text-center space-y-3">
                  <Upload className="w-6 h-6 text-slate-400 mx-auto" />
                  <div className="text-sm text-slate-200">Upload PNG, JPEG, or WebP</div>
                  <p className="text-xs text-slate-400">Maximum size 2 MB. Square 1:1 images work best in Telegram.</p>
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={generating}
                    className="px-4 py-2 rounded-lg bg-[#1E2538] border border-slate-700 text-xs font-semibold text-[#EDF0F7] hover:bg-slate-700/60 cursor-pointer"
                  >
                    Choose Image File
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
