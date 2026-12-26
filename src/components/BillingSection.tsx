import { useEffect, useState } from 'react';
import { apiRequest } from '../lib/api';
import type { CreditTxItem, PlanItem } from '../types';

export function BillingSection({ refreshKey }: { refreshKey: number }) {
  const [plans, setPlans] = useState<PlanItem[]>([]);
  const [ledger, setLedger] = useState<CreditTxItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    setLoading(true);
    apiRequest<{ plans: PlanItem[]; ledger: CreditTxItem[] }>('/api/admin/billing')
      .then((res) => {
        setPlans(res.plans);
        setLedger(res.ledger);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load billing data.'))
      .finally(() => setLoading(false));
  }, [refreshKey]);

  if (loading) {
    return <div className="h-[240px] rounded-xl bg-[#0F1320] border border-slate-800 animate-pulse" />;
  }
  if (error) {
    return <div className="rounded-xl bg-red-500/10 border border-red-500/30 p-5 text-sm text-red-200">{error}</div>;
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        {plans.map((p) => (
          <div key={p.code} className="rounded-xl bg-[#0F1320] border border-slate-800/80 p-6 flex flex-col justify-between gap-4">
            <div>
              <div className="flex items-baseline justify-between">
                <h3 className="text-lg font-semibold text-[#EDF0F7]">{p.name}</h3>
                <span className="text-sm font-mono tabular-nums text-slate-300">
                  {p.price_usd_cents === 0 ? '$0' : `$${(p.price_usd_cents / 100).toFixed(0)}/mo`}
                </span>
              </div>
              <p className="text-xs text-slate-400 mt-2 leading-relaxed">{p.description}</p>
            </div>
            <dl className="space-y-2 pt-3 border-t border-slate-800/70 text-xs">
              <div className="flex justify-between">
                <dt className="text-slate-400">Daily messages</dt>
                <dd className="font-mono tabular-nums text-[#EDF0F7]">{p.daily_message_limit}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-400">Context window msgs</dt>
                <dd className="font-mono tabular-nums text-[#EDF0F7]">{p.context_message_limit}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-400">Memory item limit</dt>
                <dd className="font-mono tabular-nums text-[#EDF0F7]">{p.memory_item_limit}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-400">Premium characters</dt>
                <dd className="text-[#EDF0F7]">{p.allow_premium_characters ? 'Included' : 'Free only'}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-400">Monthly credits</dt>
                <dd className="font-mono tabular-nums text-[#EDF0F7]">{p.monthly_credits}</dd>
              </div>
            </dl>
          </div>
        ))}
      </div>

      <div className="rounded-xl bg-[#0F1320] border border-slate-800/80 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-800/70 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-[#EDF0F7]">Credit Audit Ledger</h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Every adjustment records an immutable balance snapshot and reason. No fake payments are integrated.
            </p>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-[#151A2B]/60 text-xs text-slate-400">
              <tr>
                <th className="text-left font-medium px-4 py-3">User</th>
                <th className="text-left font-medium px-4 py-3">Type</th>
                <th className="text-right font-medium px-4 py-3">Amount</th>
                <th className="text-right font-medium px-4 py-3">Balance After</th>
                <th className="text-left font-medium px-4 py-3">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {ledger.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-10 text-center text-slate-400">
                    No credit transactions recorded yet. Adjust credits from the Users section to create an audited ledger entry.
                  </td>
                </tr>
              ) : (
                ledger.map((tx) => (
                  <tr key={tx.id}>
                    <td className="px-4 py-3 text-[#EDF0F7]">{tx.display_name || tx.user_id.slice(0, 8)}</td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-300">{tx.tx_type}</td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums text-[#EDF0F7]">
                      {tx.amount > 0 ? `+${tx.amount}` : tx.amount}
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums text-slate-300">{tx.balance_after}</td>
                    <td className="px-4 py-3 text-slate-400">{tx.reason}</td>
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
