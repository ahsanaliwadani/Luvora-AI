import { useEffect, useMemo, useState } from 'react';
import { Check, Copy, Download, FileCode, Folder, Search } from 'lucide-react';
import { apiRequest, downloadRepoZip } from '../lib/api';
import type { RepoNode } from '../types';

export function RepoExplorerSection() {
  const [nodes, setNodes] = useState<RepoNode[]>([]);
  const [totalFiles, setTotalFiles] = useState(0);
  const [selectedPath, setSelectedPath] = useState('README.md');
  const [content, setContent] = useState('');
  const [filterText, setFilterText] = useState('');
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState('');
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    apiRequest<{ total_files: number; nodes: RepoNode[] }>('/api/admin/repo/tree')
      .then((res) => {
        setNodes(res.nodes);
        setTotalFiles(res.total_files);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load repository files.'));
  }, []);

  useEffect(() => {
    if (!selectedPath) return;
    apiRequest<{ content: string }>(`/api/admin/repo/file?path=${encodeURIComponent(selectedPath)}`)
      .then((res) => setContent(res.content))
      .catch((err) => setContent(err instanceof Error ? err.message : 'Unable to read file.'));
  }, [selectedPath]);

  const visibleNodes = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    if (!q) return nodes;
    return nodes.filter((node) => node.type === 'file' && node.path.toLowerCase().includes(q));
  }, [nodes, filterText]);

  const lineCount = useMemo(() => (content ? content.split('\n').length : 0), [content]);

  async function handleZip() {
    setDownloading(true);
    setError('');
    try {
      await downloadRepoZip();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Download failed.');
    } finally {
      setDownloading(false);
    }
  }

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setError('Clipboard copy was blocked by browser permissions.');
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h3 className="text-base font-semibold text-[#EDF0F7]">Deployable Repository (`luvora-ai/`)</h3>
          <p className="text-sm text-slate-400 mt-0.5 tabular-nums">
            {totalFiles} source, migration, script, Docker, Nginx, systemd, test, and doc files ready for GitHub & Oracle Cloud ARM64.
          </p>
        </div>
        <button
          onClick={handleZip}
          disabled={downloading}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] disabled:opacity-60 text-sm font-semibold text-white whitespace-nowrap shrink-0 cursor-pointer"
        >
          <Download className="w-4 h-4" />
          {downloading ? 'Packaging…' : 'Download luvora-ai.zip'}
        </button>
      </div>

      {error && <div className="rounded-lg bg-red-500/10 border border-red-500/30 px-4 py-3 text-sm text-red-200">{error}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
        <div className="lg:col-span-4 rounded-xl bg-[#0F1320] border border-slate-800/80 p-3 flex flex-col max-h-[600px]">
          <div className="relative mb-2.5">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              placeholder="Filter files by path…"
              className="w-full pl-8 pr-2.5 py-1.5 rounded-lg bg-[#151A2B] border border-slate-800 text-xs text-[#EDF0F7] placeholder:text-slate-500 focus:outline-none focus:ring-1 focus:ring-[#7C5CFF]"
            />
          </div>
          <div className="space-y-0.5 overflow-y-auto flex-1">
            {visibleNodes.length === 0 ? (
              <div className="px-2 py-6 text-center text-xs text-slate-500">No files match "{filterText}".</div>
            ) : (
              visibleNodes.map((node) => {
                const depth = filterText.trim() ? 0 : node.path.split('/').length - 1;
                if (node.type === 'dir') {
                  return (
                    <div
                      key={node.path}
                      style={{ paddingLeft: `${depth * 14 + 8}px` }}
                      className="flex items-center gap-2 py-1.5 text-xs font-medium text-slate-400"
                    >
                      <Folder className="w-3.5 h-3.5 text-blue-400 shrink-0" />
                      <span className="truncate">{node.name}</span>
                    </div>
                  );
                }
                const active = selectedPath === node.path;
                return (
                  <button
                    key={node.path}
                    onClick={() => setSelectedPath(node.path)}
                    style={{ paddingLeft: `${depth * 14 + 8}px` }}
                    className={`w-full flex items-center justify-between gap-2 py-1.5 pr-2 rounded-md text-left text-xs transition-colors cursor-pointer ${
                      active ? 'bg-[#7C5CFF]/20 text-[#EDF0F7]' : 'text-slate-300 hover:bg-[#151A2B]'
                    }`}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <FileCode className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                      <span className="truncate font-mono">{filterText.trim() ? node.path : node.name}</span>
                    </span>
                    {node.size !== undefined && (
                      <span className="text-[11px] text-slate-500 tabular-nums shrink-0">
                        {(node.size / 1024).toFixed(1)}k
                      </span>
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>

        <div className="lg:col-span-8 rounded-xl bg-[#0F1320] border border-slate-800/80 flex flex-col overflow-hidden max-h-[600px]">
          <div className="px-4 py-2.5 border-b border-slate-800/70 flex items-center justify-between gap-3 bg-[#151A2B]/50">
            <span className="text-xs font-mono text-slate-200 truncate">luvora-ai/{selectedPath}</span>
            <div className="flex items-center gap-3 shrink-0">
              <span className="text-[11px] text-slate-400 tabular-nums">{lineCount} lines</span>
              <button
                type="button"
                onClick={handleCopy}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-[#0F1320] border border-slate-700 text-[11px] text-slate-200 hover:text-white cursor-pointer"
              >
                {copied ? <Check className="w-3 h-3 text-emerald-300" /> : <Copy className="w-3 h-3" />}
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
          <pre className="flex-1 p-4 text-xs font-mono text-slate-300 overflow-auto leading-relaxed whitespace-pre">
            {content}
          </pre>
        </div>
      </div>
    </div>
  );
}
