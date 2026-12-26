import { useState, type FormEvent } from 'react';
import { Lock, ShieldCheck } from 'lucide-react';
import { apiRequest, setAuthToken } from '../lib/api';
import type { AdminProfile } from '../types';

interface AuthGateProps {
  setupRequired: boolean;
  envOverride: boolean;
  onAuthenticated: (admin: AdminProfile) => void;
}

export function AuthGate({ setupRequired, envOverride, onAuthenticated }: AuthGateProps) {
  const [username, setUsername] = useState(setupRequired ? 'admin' : '');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError('');
    setSubmitting(true);
    try {
      const endpoint = setupRequired ? '/api/auth/bootstrap' : '/api/auth/login';
      const body = setupRequired ? { username, email, password } : { username, password };
      const res = await apiRequest<{ token: string; admin: AdminProfile }>(endpoint, {
        method: 'POST',
        body: JSON.stringify(body),
      });
      setAuthToken(res.token);
      onAuthenticated(res.admin);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#090B12] text-[#EDF0F7] flex items-center justify-center px-4 py-10">
      <div className="w-full max-w-[420px] bg-[#0F1320] border border-slate-800/80 rounded-xl p-7">
        <div className="flex items-center gap-3 mb-2">
          <div className="w-9 h-9 rounded-lg bg-[#7C5CFF]/15 flex items-center justify-center text-[#A78BFA]">
            {setupRequired ? <ShieldCheck className="w-5 h-5" /> : <Lock className="w-5 h-5" />}
          </div>
          <h1 className="text-xl font-semibold tracking-tight">Luvora AI</h1>
        </div>
        <p className="text-sm text-slate-400 leading-relaxed mb-6">
          {setupRequired
            ? 'First-run setup: create your administrator password. This setup form locks permanently once claimed.'
            : envOverride
              ? 'Sign in as admin using the password configured in LUVORA_ADMIN_PASSWORD.'
              : 'Sign in to manage characters, Telegram users, local AI inference, and deployment files.'}
        </p>

        {error && (
          <div role="alert" className="mb-4 rounded-lg bg-red-500/10 border border-red-500/30 px-3.5 py-2.5 text-sm text-red-200">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <label className="block space-y-1.5">
            <span className="text-xs font-medium text-slate-300">Username</span>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
              autoComplete="username"
              placeholder="admin"
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3.5 py-2.5 text-sm text-[#EDF0F7] placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[#7C5CFF]"
            />
          </label>

          {setupRequired && (
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-300">Email (optional)</span>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="operator@example.com"
                className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3.5 py-2.5 text-sm text-[#EDF0F7] placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[#7C5CFF]"
              />
            </label>
          )}

          <label className="block space-y-1.5">
            <span className="text-xs font-medium text-slate-300">
              {setupRequired ? 'New Password (minimum 10 characters)' : 'Password'}
            </span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={setupRequired ? 10 : 8}
              autoComplete={setupRequired ? 'new-password' : 'current-password'}
              placeholder="••••••••••"
              className="w-full rounded-lg bg-[#151A2B] border border-slate-800 px-3.5 py-2.5 text-sm text-[#EDF0F7] placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[#7C5CFF]"
            />
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-[#7C5CFF] hover:bg-[#6D4CFF] disabled:opacity-60 px-4 py-2.5 text-sm font-semibold text-white transition-colors cursor-pointer"
          >
            {submitting ? 'Verifying…' : setupRequired ? 'Claim Admin Account' : 'Sign In'}
          </button>
        </form>

        <p className="mt-5 text-xs text-slate-500 leading-relaxed">
          Passwords are hashed on the server with scrypt and session tokens remain strictly in memory.
        </p>
      </div>
    </div>
  );
}
