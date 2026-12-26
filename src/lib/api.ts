// Session token lives strictly in JS memory — never localStorage or sessionStorage.
let memoryToken = '';

export function setAuthToken(token: string) {
  memoryToken = token;
}

export function getAuthToken(): string {
  return memoryToken;
}

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function apiRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (memoryToken) {
    headers.Authorization = `Bearer ${memoryToken}`;
  }
  const resp = await fetch(path, { ...options, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const payload = data as { error?: string; code?: string };
    throw new ApiError(payload.error || `Request failed (${resp.status})`, resp.status, payload.code);
  }
  return data as T;
}

export async function downloadRepoZip(): Promise<void> {
  const resp = await fetch('/api/admin/repo/download-zip', {
    headers: memoryToken ? { Authorization: `Bearer ${memoryToken}` } : {},
  });
  if (!resp.ok) {
    throw new Error('Could not generate repository ZIP archive.');
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'luvora-ai.zip';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function downloadBackup(name: string): Promise<void> {
  const resp = await fetch(`/api/admin/backups/${encodeURIComponent(name)}/download`, {
    headers: memoryToken ? { Authorization: `Bearer ${memoryToken}` } : {},
  });
  if (!resp.ok) {
    throw new Error('Could not download backup snapshot.');
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
