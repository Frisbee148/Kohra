import { History, Zap } from 'lucide-react';
import type { AuditEvent, ConcurrencyDemoResult } from '../types';

interface Props {
  events: AuditEvent[];
  concurrencyResult: ConcurrencyDemoResult | null;
  busy: boolean;
  pendingProposalCount: number;
  onRunConcurrencyTest: () => Promise<void>;
  onSimulateStateChange: () => Promise<void>;
}

export function AuditHistory({
  events,
  concurrencyResult,
  busy,
  pendingProposalCount,
  onRunConcurrencyTest,
  onSimulateStateChange,
}: Props) {
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      {/* Concurrency & Reliability Verification Panel */}
      <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
        <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-stone-700">
          <Zap className="h-4 w-4 text-amber-600" />
          Concurrency & Stale Safety Demo
        </h2>
        <p className="mt-1.5 text-xs text-stone-600">
          Fires two simultaneous 2-seat allocation requests against <strong>CAB-02</strong> (4 capacity, 2 occupied) directly into the Java 21 Booking Service to prove zero overbooking.
        </p>
        <button
          type="button"
          disabled={busy}
          onClick={onRunConcurrencyTest}
          className="mt-3 w-full rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-950 transition hover:bg-amber-100 disabled:opacity-50"
        >
          Run 2x2-Seat Concurrency Race on CAB-02
        </button>

        <p className="mt-4 border-t border-stone-100 pt-3 text-xs text-stone-600">
          Books and releases one seat, as another coordinator might, while a proposal is waiting. Approving that
          proposal is then refused.
        </p>
        <button
          type="button"
          disabled={busy || pendingProposalCount === 0}
          onClick={onSimulateStateChange}
          className="mt-2 w-full rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-950 transition hover:bg-amber-100 disabled:opacity-50"
        >
          Simulate Concurrent State Change (Make Proposal Stale)
        </button>
        {pendingProposalCount === 0 && (
          <p className="mt-1.5 text-[11px] text-stone-500">Submit a disruption first: no proposal is waiting.</p>
        )}

        {concurrencyResult && (
          <div className="mt-3 space-y-2 rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs">
            <p className="font-semibold text-stone-800">
              {concurrencyResult.cabId} Final Occupancy: {concurrencyResult.cabOccupiedSeats} seats (v
              {concurrencyResult.stateVersion})
            </p>
            {concurrencyResult.results.map((r) => (
              <div
                key={r.request}
                className={`rounded px-2.5 py-1.5 font-mono text-[11px] ${
                  r.outcome === 'SUCCESS'
                    ? 'bg-emerald-100 text-emerald-900'
                    : 'bg-rose-100 text-rose-900'
                }`}
              >
                Request #{r.request}: {r.outcome}
                {r.error?.errorCode ? ` (${r.error.errorCode})` : ''}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Audit Ledger */}
      <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs lg:col-span-2">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-stone-700">
            <History className="h-4 w-4 text-teal-700" />
            Chronological Audit History
          </h2>
          <span className="text-xs text-stone-500">{events.length} recorded event(s)</span>
        </div>

        <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
          {[...events].reverse().map((ev) => (
            <div
              key={ev.auditId}
              className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-stone-100 bg-stone-50/70 px-3 py-2 text-xs"
            >
              <div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-[11px] font-bold text-teal-800">
                    {ev.eventType}
                  </span>
                  <span className="rounded bg-stone-200/80 px-1.5 py-0.5 font-mono text-[10px] text-stone-700">
                    {ev.outcome}
                  </span>
                  <span className="font-mono text-[10px] text-stone-500">v{ev.stateVersion}</span>
                  {ev.proposalId && (
                    <span className="font-mono text-[10px] text-stone-500">{ev.proposalId}</span>
                  )}
                </div>
                <p className="mt-1 text-stone-700">{ev.message}</p>
              </div>
              <div className="text-right font-mono text-[10px] text-stone-400">
                <div>{ev.actor}</div>
                <div>{new Date(ev.timestamp).toLocaleTimeString()}</div>
              </div>
            </div>
          ))}
          {events.length === 0 && (
            <p className="text-xs italic text-stone-400">No audit entries recorded yet.</p>
          )}
        </div>
      </section>
    </div>
  );
}
