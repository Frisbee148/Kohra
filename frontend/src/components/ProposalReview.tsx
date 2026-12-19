import { useState } from 'react';
import { CheckCircle2, XCircle, ArrowRight, ShieldCheck, AlertOctagon } from 'lucide-react';
import type { Proposal } from '../types';

interface Props {
  proposal: Proposal;
  currentStateVersion: number;
  busy: boolean;
  onApproveAndCommit: (proposalId: string, hostActor: string, authToken: string) => Promise<void>;
  onReject: (proposalId: string, hostActor: string, authToken: string, reason: string) => Promise<void>;
}

function formatMetric(val: number | 'unavailable', prefix = '', suffix = '') {
  if (val === 'unavailable') return 'Unavailable';
  return `${prefix}${val.toLocaleString('en-IN')}${suffix}`;
}

export function ProposalReview({
  proposal,
  currentStateVersion,
  busy,
  onApproveAndCommit,
  onReject,
}: Props) {
  const [hostActor, setHostActor] = useState('Rajiv Sharma (Host)');
  const [authToken, setAuthToken] = useState('kohra-host-approve');
  const [rejectReason, setRejectReason] = useState('Coordinator declined proposed change');

  const isStale = proposal.sourceStateVersion !== currentStateVersion && proposal.status === 'AWAITING_APPROVAL';
  const canAct = proposal.status === 'AWAITING_APPROVAL' && proposal.validationResult?.valid;
  const impact = proposal.impactAnalysis;

  const statusBadge =
    proposal.status === 'COMMITTED'
      ? { text: 'COMMITTED TO BOOKING SERVICE', cls: 'bg-emerald-100 text-emerald-900 border-emerald-300' }
      : proposal.status === 'REJECTED'
        ? { text: 'REJECTED BY HOST', cls: 'bg-stone-200 text-stone-700 border-stone-300' }
        : proposal.status === 'FAILED' || proposal.solverStatus === 'INFEASIBLE'
          ? { text: `FAILED / ${proposal.solverStatus}`, cls: 'bg-rose-100 text-rose-900 border-rose-300' }
          : isStale
            ? { text: 'STALE — STATE VERSION CHANGED', cls: 'bg-amber-200 text-amber-950 border-amber-400' }
            : { text: 'PROPOSED — NOT YET COMMITTED', cls: 'bg-amber-100 text-amber-900 border-amber-300' };

  return (
    <section className="rounded-xl border-2 border-teal-700/30 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-stone-200 pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs font-bold text-teal-800">{proposal.proposalId}</span>
            <span className={`rounded-full border px-2.5 py-0.5 text-xs font-bold ${statusBadge.cls}`}>
              {statusBadge.text}
            </span>
            <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-semibold text-stone-700">
              Solver: {proposal.solverStatus}
            </span>
            <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs font-mono text-stone-600">
              Bound to v{proposal.sourceStateVersion} (Current v{currentStateVersion})
            </span>
          </div>
          <h2 className="mt-2 text-lg font-semibold text-stone-900">
            Disruption Impact Analysis & Proposal Comparison
          </h2>
          <p className="mt-0.5 text-xs text-stone-600">
            Train <strong>{proposal.trainId}</strong> delayed by{' '}
            <strong>{proposal.delayMinutes} min</strong> (Revised arrival{' '}
            <strong>{proposal.revisedArrival}</strong>)
          </p>
        </div>
      </div>

      {/* Explicit infeasibility / failure callout */}
      {(proposal.failureReason || proposal.solverStatus === 'INFEASIBLE') && (
        <div className="mt-4 flex items-start gap-2.5 rounded-lg border border-rose-300 bg-rose-50 p-3.5 text-sm text-rose-900">
          <AlertOctagon className="mt-0.5 h-5 w-5 shrink-0 text-rose-700" />
          <div>
            <p className="font-semibold">No Feasible Allocation Could Be Committed</p>
            <p className="mt-0.5 text-xs">{proposal.failureReason}</p>
          </div>
        </div>
      )}

      {/* Before / After Impact Metrics */}
      {impact && (
        <div className="mt-4 grid gap-3 sm:grid-cols-4">
          <div className="rounded-lg border border-stone-200 bg-stone-50 p-3">
            <p className="text-[11px] font-semibold uppercase text-stone-500">Estimated Fleet Cost</p>
            <p className="mt-1 flex items-center gap-1.5 text-sm font-semibold text-stone-900">
              <span>{formatMetric(impact.before_estimated_cost, '₹')}</span>
              <ArrowRight className="h-3.5 w-3.5 text-stone-400" />
              <span className="text-teal-800">{formatMetric(impact.after_estimated_cost, '₹')}</span>
            </p>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 p-3">
            <p className="text-[11px] font-semibold uppercase text-stone-500">Avg Guest Wait Time</p>
            <p className="mt-1 flex items-center gap-1.5 text-sm font-semibold text-stone-900">
              <span>{formatMetric(impact.before_avg_waiting_minutes, '', ' min')}</span>
              <ArrowRight className="h-3.5 w-3.5 text-stone-400" />
              <span className="text-teal-800">
                {formatMetric(impact.after_avg_waiting_minutes, '', ' min')}
              </span>
            </p>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 p-3">
            <p className="text-[11px] font-semibold uppercase text-stone-500">Affected Guests</p>
            <p className="mt-1 text-sm font-semibold text-stone-900">
              {impact.affected_guest_ids.length} affected · {impact.untouched_guest_ids.length} untouched
            </p>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 p-3">
            <p className="text-[11px] font-semibold uppercase text-stone-500">Affected Cabs</p>
            <p className="mt-1 text-sm font-mono font-semibold text-stone-900">
              {impact.affected_cab_ids.join(', ') || 'None'}
            </p>
          </div>
        </div>
      )}

      {impact?.tradeoff_explanation && (
        <p className="mt-3 rounded-lg bg-teal-50/70 px-3.5 py-2.5 text-xs text-teal-950">
          <strong>Explanation:</strong> {impact.tradeoff_explanation}
        </p>
      )}

      {/* Side-by-Side Original vs Proposed Table */}
      {impact && impact.changed_assignments.length > 0 && (
        <div className="mt-4 overflow-x-auto rounded-lg border border-stone-200">
          <table className="w-full text-left text-xs">
            <thead className="bg-stone-100 text-[11px] uppercase tracking-wider text-stone-600">
              <tr>
                <th className="px-3 py-2">Guest</th>
                <th className="px-3 py-2">Original Cab & Pickup</th>
                <th className="px-3 py-2">Proposed Cab & Pickup</th>
                <th className="px-3 py-2">Change</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {impact.changed_assignments.map((row) => (
                <tr key={row.guestId} className="bg-white">
                  <td className="px-3 py-2 font-medium text-stone-900">
                    {row.guestName}{' '}
                    <span className="font-mono text-stone-400">({row.guestId})</span>
                  </td>
                  <td className="px-3 py-2 font-mono text-stone-600">
                    {row.fromCabId ?? 'Unassigned'} · {row.fromPickupTime ?? '—'}
                  </td>
                  <td className="px-3 py-2 font-mono font-semibold text-teal-900">
                    {row.toCabId} · {row.toPickupTime}
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                        row.changed
                          ? 'bg-amber-100 text-amber-900'
                          : 'bg-stone-100 text-stone-600'
                      }`}
                    >
                      {row.changed ? 'Moved' : 'Unchanged'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Deterministic Guardrail Validation Checklist */}
      {proposal.validationResult?.checks && (
        <div className="mt-4">
          <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-stone-600">
            <ShieldCheck className="h-4 w-4 text-teal-700" />
            Deterministic Guardrail Checks
          </h3>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {proposal.validationResult.checks.map((chk) => (
              <div
                key={chk.rule}
                className={`flex items-start gap-2 rounded-lg border p-2.5 text-xs ${
                  chk.passed
                    ? 'border-emerald-200 bg-emerald-50/50 text-emerald-950'
                    : 'border-rose-200 bg-rose-50 text-rose-950'
                }`}
              >
                {chk.passed ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                ) : (
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                )}
                <div>
                  <p className="font-mono text-[11px] font-bold">{chk.rule}</p>
                  <p className="mt-0.5 text-[11px] opacity-90">{chk.detail}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Explicit Host Approval & Commit Controls */}
      {proposal.status === 'AWAITING_APPROVAL' && (
        <div className="mt-5 rounded-lg border border-stone-200 bg-stone-50 p-4">
          <p className="text-xs font-semibold uppercase tracking-wider text-stone-600">
            Host Approval Gate (No Booking Changes Occur Until Approved)
          </p>
          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            <div>
              <label className="block text-[11px] font-medium text-stone-500">Host Actor</label>
              <input
                type="text"
                value={hostActor}
                onChange={(e) => setHostActor(e.target.value)}
                className="mt-1 w-full rounded-md border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-stone-500">Host Auth Token</label>
              <input
                type="password"
                value={authToken}
                onChange={(e) => setAuthToken(e.target.value)}
                className="mt-1 w-full rounded-md border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-stone-500">Rejection Note (if rejecting)</label>
              <input
                type="text"
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
                className="mt-1 w-full rounded-md border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
              />
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={busy || !canAct}
              onClick={() => onApproveAndCommit(proposal.proposalId, hostActor, authToken)}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-700 px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-emerald-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <CheckCircle2 className="h-4 w-4" />
              Approve & Commit Plan (v{proposal.sourceStateVersion})
            </button>

            <button
              type="button"
              disabled={busy}
              onClick={() => onReject(proposal.proposalId, hostActor, authToken, rejectReason)}
              className="inline-flex items-center gap-2 rounded-lg border border-stone-300 bg-white px-4 py-2 text-sm font-semibold text-stone-700 transition hover:bg-stone-100 disabled:opacity-50"
            >
              <XCircle className="h-4 w-4 text-rose-600" />
              Reject Proposal
            </button>

            {isStale && (
              <span className="text-xs font-medium text-amber-800">
                Warning: State version advanced to v{currentStateVersion}; committing will be rejected as STALE.
              </span>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
