import type { Proposal } from './types';

/** A pending proposal turns stale as soon as bookings change, before the backend is asked to commit it. */
export function isStale(proposal: Proposal, currentStateVersion: number) {
  return proposal.status === 'AWAITING_APPROVAL' && proposal.sourceStateVersion !== currentStateVersion;
}

export function displayStatus(proposal: Proposal, currentStateVersion: number) {
  return isStale(proposal, currentStateVersion) ? 'STALE' : proposal.status;
}

const STATUS_CLASSES: Record<string, string> = {
  COMMITTED: 'bg-emerald-100 text-emerald-900 border-emerald-300',
  REJECTED: 'bg-stone-200 text-stone-700 border-stone-300',
  EXPIRED: 'bg-stone-200 text-stone-700 border-stone-300',
  FAILED: 'bg-rose-100 text-rose-900 border-rose-300',
  STALE: 'bg-amber-200 text-amber-950 border-amber-400',
};

export function statusClasses(status: string) {
  return STATUS_CLASSES[status] ?? 'bg-amber-100 text-amber-900 border-amber-300';
}

export function formatMetric(value: number | 'unavailable' | undefined, prefix = '', suffix = '') {
  if (value === undefined || value === 'unavailable') return 'Unavailable';
  return `${prefix}${value.toLocaleString('en-IN')}${suffix}`;
}
