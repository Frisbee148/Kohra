import { useState } from 'react';
import { GitCompareArrows, ListChecks } from 'lucide-react';
import { displayStatus, formatMetric, statusClasses } from '../proposalStatus';
import type { Proposal } from '../types';
import { presetLabel } from './WeightControls';

interface Props {
  proposals: Proposal[];
  activeProposalId?: string;
  currentStateVersion: number;
  onSelect: (proposal: Proposal) => void;
}

export function ProposalHistory({ proposals, activeProposalId, currentStateVersion, onSelect }: Props) {
  const [filter, setFilter] = useState('ALL');
  const [comparedIds, setComparedIds] = useState<string[]>([]);

  const newestFirst = [...proposals].reverse();
  const statuses = [...new Set(newestFirst.map((p) => displayStatus(p, currentStateVersion)))];
  // The chosen status can disappear, e.g. when its last proposal is approved
  const activeFilter = statuses.includes(filter) ? filter : 'ALL';
  const visible = newestFirst.filter(
    (p) => activeFilter === 'ALL' || displayStatus(p, currentStateVersion) === activeFilter,
  );
  const compared = comparedIds
    .map((id) => proposals.find((p) => p.proposalId === id))
    .filter((p): p is Proposal => p !== undefined);

  function toggleCompared(id: string) {
    // Picking a third proposal replaces the older of the two
    setComparedIds((ids) => (ids.includes(id) ? ids.filter((i) => i !== id) : [...ids, id].slice(-2)));
  }

  return (
    <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-stone-700">
          <ListChecks className="h-4 w-4 text-teal-700" />
          Proposal History
        </h2>
        <label className="flex items-center gap-2 text-xs text-stone-600">
          Status
          <select
            value={activeFilter}
            onChange={(e) => setFilter(e.target.value)}
            className="rounded-md border border-stone-300 bg-white px-2 py-1 text-xs"
          >
            <option value="ALL">All ({proposals.length})</option>
            {statuses.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
      </div>

      <ul className="mt-3 max-h-64 space-y-2 overflow-y-auto">
        {visible.map((p) => {
          const status = displayStatus(p, currentStateVersion);
          const viewing = p.proposalId === activeProposalId;
          return (
            <li
              key={p.proposalId}
              className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border px-3 py-2 text-xs ${
                viewing ? 'border-teal-600 bg-teal-50/60' : 'border-stone-200'
              }`}
            >
              <input
                type="checkbox"
                aria-label={`Compare ${p.proposalId}`}
                checked={comparedIds.includes(p.proposalId)}
                onChange={() => toggleCompared(p.proposalId)}
                className="h-4 w-4 accent-teal-800"
              />
              <span className="font-mono font-bold text-teal-800">{p.proposalId}</span>
              <span className={`rounded-full border px-2 py-0.5 text-[11px] font-bold ${statusClasses(status)}`}>
                {status}
              </span>
              <span className="text-stone-600">
                {p.trainId} → {p.revisedArrival}
                {p.disruptionScope === 'GUESTS' && ` · ${p.impactAnalysis?.affected_guest_ids?.length ?? 0} guest(s) only`}
              </span>
              <span className="text-stone-400">{new Date(p.createdAt).toLocaleTimeString()}</span>
              <button
                type="button"
                onClick={() => onSelect(p)}
                disabled={viewing}
                className="ml-auto rounded-md border border-stone-300 bg-white px-2.5 py-1 font-semibold text-stone-700 hover:bg-stone-50 disabled:opacity-50"
              >
                {viewing ? 'Viewing' : 'View'}
              </button>
            </li>
          );
        })}
      </ul>

      {compared.length === 2 ? (
        <Comparison left={compared[0]} right={compared[1]} currentStateVersion={currentStateVersion} />
      ) : (
        proposals.length > 1 && (
          <p className="mt-2 text-[11px] text-stone-500">Tick two proposals to compare them side by side.</p>
        )
      )}
    </section>
  );
}

function Comparison({ left, right, currentStateVersion }: { left: Proposal; right: Proposal; currentStateVersion: number }) {
  const cabOf = (p: Proposal, guestId: string) => {
    const a = p.proposedAssignments.find((x) => x.guestId === guestId);
    return a ? `${a.cabId} · ${a.pickupTime}` : '—';
  };
  const names = new Map(
    [left, right].flatMap((p) => (p.impactAnalysis?.changed_assignments ?? []).map((c) => [c.guestId, c.guestName])),
  );
  const guestIds = [
    ...new Set([left, right].flatMap((p) => p.proposedAssignments.map((a) => a.guestId))),
  ].sort();
  const weights = (p: Proposal) => p.impactAnalysis?.objective_weights;

  const rows: Array<[string, (p: Proposal) => string]> = [
    ['Status', (p) => displayStatus(p, currentStateVersion)],
    ['Disruption', (p) => `${p.trainId} → ${p.revisedArrival}`],
    ['Priorities', (p) => { const w = weights(p); return w ? presetLabel(w) : '—'; }],
    ['Fleet cost', (p) => formatMetric(p.impactAnalysis?.after_estimated_cost, '₹')],
    ['Average wait', (p) => formatMetric(p.impactAnalysis?.after_avg_waiting_minutes, '', ' min')],
    ['Reason', (p) => p.failureReason ?? '—'],
    ...guestIds.map((id): [string, (p: Proposal) => string] => [names.get(id) ?? id, (p) => cabOf(p, id)]),
  ];

  return (
    <div className="mt-4 overflow-x-auto rounded-lg border border-stone-200">
      <table className="w-full text-left text-xs">
        <caption className="sr-only">Comparison of two proposals</caption>
        <thead className="bg-stone-100 text-stone-600">
          <tr>
            <th className="px-3 py-2">
              <GitCompareArrows className="h-4 w-4" aria-label="Compared attribute" />
            </th>
            {[left, right].map((p) => (
              <th key={p.proposalId} className="px-3 py-2 font-mono">
                {p.proposalId}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {rows.map(([label, value]) => {
            const [a, b] = [value(left), value(right)];
            return (
              <tr key={label} className={a === b ? '' : 'bg-amber-50'}>
                <th scope="row" className="px-3 py-2 font-medium text-stone-600">
                  {label}
                </th>
                <td className="px-3 py-2 text-stone-900">{a}</td>
                <td className="px-3 py-2 text-stone-900">{b}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
