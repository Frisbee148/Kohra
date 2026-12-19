import type {
  AuditEvent,
  BookingStateSnapshot,
  ConcurrencyDemoResult,
  DisruptionIntakeResponse,
  Proposal,
} from './types';

export interface KohraApiClient {
  getState(): Promise<BookingStateSnapshot>;
  loadSampleData(): Promise<BookingStateSnapshot>;
  getAudit(): Promise<AuditEvent[]>;
  submitDisruption(payload: {
    message: string;
    clarificationReply?: string;
  }): Promise<DisruptionIntakeResponse>;
  approveAndCommit(
    proposalId: string,
    payload: {
      hostActor: string;
      authToken: string;
      expectedVersion: number;
      reason?: string;
    },
  ): Promise<{ proposal: Proposal; commit: { status: string; newStateVersion: number; message: string } }>;
  rejectProposal(
    proposalId: string,
    payload: { hostActor: string; authToken: string; reason: string },
  ): Promise<Proposal>;
  simulateConcurrency(cabId?: string, seatsPerRequest?: number): Promise<ConcurrencyDemoResult>;
}

async function parseJsonOrThrow<T>(response: Response): Promise<T> {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data?.detail ?? data;
    const msg = detail?.message || detail?.errorCode || `HTTP ${response.status}`;
    throw new Error(msg);
  }
  return data as T;
}

export const defaultApiClient: KohraApiClient = {
  async getState() {
    return parseJsonOrThrow(await fetch('/api/state'));
  },
  async loadSampleData() {
    return parseJsonOrThrow(await fetch('/api/sample-data/load', { method: 'POST' }));
  },
  async getAudit() {
    return parseJsonOrThrow(await fetch('/api/audit'));
  },
  async submitDisruption(payload) {
    return parseJsonOrThrow(
      await fetch('/api/disruptions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }),
    );
  },
  async approveAndCommit(proposalId, payload) {
    return parseJsonOrThrow(
      await fetch(`/api/proposals/${proposalId}/approve-and-commit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }),
    );
  },
  async rejectProposal(proposalId, payload) {
    return parseJsonOrThrow(
      await fetch(`/api/proposals/${proposalId}/reject`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }),
    );
  },
  async simulateConcurrency(cabId = 'CAB-02', seatsPerRequest = 2) {
    return parseJsonOrThrow(
      await fetch('/api/reliability/simulate-concurrency', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cabId, seatsPerRequest }),
      }),
    );
  },
};
