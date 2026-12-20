import type {
  Allocation,
  AuditEvent,
  BookingStateSnapshot,
  CommitOutcome,
  ConcurrencyDemoResult,
  DisruptionIntakeResponse,
  DisruptionSession,
  HostCredentials,
  ObjectiveWeights,
  Proposal,
  StateChangeResult,
} from './types';

export interface DisruptionSubmission {
  message?: string;
  eventId?: string;
  clarificationReply?: string;
  weights?: ObjectiveWeights;
}

export interface KohraApiClient {
  getState(): Promise<BookingStateSnapshot>;
  loadSampleData(): Promise<BookingStateSnapshot>;
  getAudit(): Promise<AuditEvent[]>;
  submitDisruption(payload: DisruptionSubmission): Promise<DisruptionIntakeResponse>;
  getDisruption(eventId: string): Promise<DisruptionIntakeResponse>;
  listOpenClarifications(): Promise<DisruptionSession[]>;
  approveAndCommit(
    proposalId: string,
    payload: HostCredentials & { expectedVersion: number; reason?: string },
  ): Promise<{ proposal: Proposal; commit: CommitOutcome }>;
  rejectProposal(proposalId: string, payload: HostCredentials & { reason: string }): Promise<Proposal>;
  allocateSeat(
    payload: HostCredentials & { guestId: string; cabId: string; pickupTime: string },
  ): Promise<Allocation>;
  releaseAllocation(allocationId: string, host: HostCredentials): Promise<void>;
  simulateConcurrency(cabId?: string, seatsPerRequest?: number): Promise<ConcurrencyDemoResult>;
  simulateStateChange(): Promise<StateChangeResult>;
}

/** Thrown when the deployment requires an access token and none, or a wrong one, was sent. */
export class UnauthenticatedError extends Error {}

const BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');
const TOKEN_KEY = 'kohra.accessToken';

/** Kept for the browser tab only. It is never part of the build, where anyone could read it. */
export function setAccessToken(token: string) {
  sessionStorage.setItem(TOKEN_KEY, token);
}

async function request<T>(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<T> {
  const token = sessionStorage.getItem(TOKEN_KEY);
  const response = await fetch(`${BASE_URL}${path}`, {
    method,
    headers: {
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...headers,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return undefined as T;

  const data = await response.json().catch(() => ({}));
  if (response.status === 401) throw new UnauthenticatedError(data?.message ?? 'Access token required');
  if (!response.ok) {
    const detail = data?.detail ?? data;
    throw new Error(detail?.message || detail?.errorCode || `HTTP ${response.status}`);
  }
  return data as T;
}

export const defaultApiClient: KohraApiClient = {
  getState: () => request('GET', '/api/state'),
  loadSampleData: () => request('POST', '/api/sample-data/load'),
  getAudit: () => request('GET', '/api/audit'),
  submitDisruption: (payload) => request('POST', '/api/disruptions', payload),
  getDisruption: (eventId) => request('GET', `/api/disruptions/${encodeURIComponent(eventId)}`),
  listOpenClarifications: () => request('GET', '/api/disruptions?status=NEEDS_CLARIFICATION'),
  approveAndCommit: (proposalId, payload) =>
    request('POST', `/api/proposals/${proposalId}/approve-and-commit`, payload),
  rejectProposal: (proposalId, payload) => request('POST', `/api/proposals/${proposalId}/reject`, payload),
  allocateSeat: (payload) => request('POST', '/api/bookings/allocate', payload),
  releaseAllocation: (allocationId, host) =>
    request('DELETE', `/api/bookings/${encodeURIComponent(allocationId)}`, undefined, {
      'X-Host-Token': host.authToken,
    }),
  simulateConcurrency: (cabId = 'CAB-02', seatsPerRequest = 2) =>
    request('POST', '/api/reliability/simulate-concurrency', { cabId, seatsPerRequest }),
  simulateStateChange: () => request('POST', '/api/reliability/simulate-state-change'),
};
