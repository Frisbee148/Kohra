import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw, Info, AlertCircle, CheckCircle2 } from 'lucide-react';
import {
  defaultApiClient,
  setAccessToken,
  UnauthenticatedError,
  type DisruptionSubmission,
  type KohraApiClient,
} from './api';
import type {
  AuditEvent,
  BookingStateSnapshot,
  ConcurrencyDemoResult,
  DisruptionIntakeResponse,
  HostCredentials,
  Proposal,
} from './types';
import { AccessTokenPrompt } from './components/AccessTokenPrompt';
import { HostAccess } from './components/HostAccess';
import { ProposalHistory } from './components/ProposalHistory';
import { DashboardStats } from './components/DashboardStats';
import { CabFleetGrid } from './components/CabFleetGrid';
import { DisruptionIntake } from './components/DisruptionIntake';
import { ProposalReview } from './components/ProposalReview';
import { AuditHistory } from './components/AuditHistory';

const IN_PROGRESS = new Set(['QUEUED', 'PROCESSING']);
const QUEUE_POLL_ATTEMPTS = 60;

const INITIAL_HOST: HostCredentials = {
  hostActor: 'Rajiv Sharma (Host)',
  // The shared development token is prefilled only by the dev server, never in a production build
  authToken: import.meta.env.DEV ? 'kohra-host-approve' : '',
};

interface AppProps {
  api?: KohraApiClient;
  queuePollMs?: number;
}

export function App({ api = defaultApiClient, queuePollMs = 1000 }: AppProps) {
  const [snapshot, setSnapshot] = useState<BookingStateSnapshot | null>(null);
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [activeProposal, setActiveProposal] = useState<Proposal | null>(null);
  const [lastIntake, setLastIntake] = useState<DisruptionIntakeResponse | null>(null);
  const [concurrencyResult, setConcurrencyResult] = useState<ConcurrencyDemoResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [host, setHost] = useState(INITIAL_HOST);
  const [locked, setLocked] = useState(false);
  const mounted = useRef(true);
  const [banner, setBanner] = useState<{ kind: 'error' | 'success'; text: string } | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [st, aud] = await Promise.all([api.getState(), api.getAudit()]);
      setSnapshot(st);
      setAudit(aud);
      setLocked(false);
      if (st.proposals.length > 0) {
        const latest = st.proposals[st.proposals.length - 1];
        setActiveProposal((prev) => {
          if (!prev) return latest;
          return st.proposals.find((p) => p.proposalId === prev.proposalId) ?? latest;
        });
      }
    } catch (err) {
      if (err instanceof UnauthenticatedError) {
        setLocked(true);
        return;
      }
      setBanner({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Unable to reach Kohra backend services.',
      });
    }
  }, [api]);

  /** Brings back a clarification that was still open when the page was closed or reloaded. */
  const restoreOpenClarification = useCallback(async () => {
    try {
      const [latest] = await api.listOpenClarifications();
      if (!latest) return;
      const restored = await api.getDisruption(latest.eventId);
      setLastIntake((current) => current ?? restored);
    } catch {
      // Only a convenience: refresh() already reports an unreachable backend
    }
  }, [api]);

  useEffect(() => {
    mounted.current = true;
    void refresh();
    void restoreOpenClarification();
    return () => {
      mounted.current = false;
    };
  }, [refresh, restoreOpenClarification]);

  /** With SQS intake the API only confirms receipt, so wait for the worker's result. */
  async function waitForResult(response: DisruptionIntakeResponse): Promise<DisruptionIntakeResponse> {
    let current = response;
    for (let i = 0; i < QUEUE_POLL_ATTEMPTS && mounted.current && IN_PROGRESS.has(current.status); i += 1) {
      await new Promise((resolve) => setTimeout(resolve, queuePollMs));
      current = await api.getDisruption(response.eventId);
    }
    return current;
  }

  async function handleLoadSampleData() {
    setBusy(true);
    setBanner(null);
    try {
      const loaded = await api.loadSampleData();
      setSnapshot(loaded);
      setActiveProposal(null);
      setLastIntake(null);
      setConcurrencyResult(null);
      setAudit(await api.getAudit());
      setBanner({ kind: 'success', text: 'Reloaded simulated winter wedding dataset (state reset to v1).' });
    } catch (err) {
      setBanner({ kind: 'error', text: err instanceof Error ? err.message : 'Failed to load sample data.' });
    } finally {
      setBusy(false);
    }
  }

  async function submitDisruption(submission: DisruptionSubmission) {
    setBusy(true);
    setBanner(null);
    try {
      const resp = await waitForResult(await api.submitDisruption(submission));
      setLastIntake(resp);
      if (resp.proposal) {
        setActiveProposal(resp.proposal);
      }
      if (resp.error) {
        setBanner({ kind: 'error', text: resp.error });
      } else if (IN_PROGRESS.has(resp.status)) {
        setBanner({ kind: 'error', text: `Event ${resp.eventId} is still queued. Check back shortly.` });
      }
      await refresh();
    } catch (err) {
      setBanner({ kind: 'error', text: err instanceof Error ? err.message : 'Disruption processing failed.' });
    } finally {
      setBusy(false);
    }
  }

  async function handleApproveAndCommit({ proposalId, sourceStateVersion }: Proposal) {
    setBusy(true);
    setBanner(null);
    try {
      const res = await api.approveAndCommit(proposalId, {
        ...host,
        expectedVersion: sourceStateVersion,
        reason: 'Explicitly approved by host coordinator',
      });
      setBanner({
        kind: 'success',
        text:
          res.commit.status === 'COMMITTED'
            ? `Proposal ${proposalId} committed by Java booking service → state v${res.commit.newStateVersion}.`
            : `Proposal ${proposalId}: ${res.commit.message}`,
      });
      await refresh();
    } catch (err) {
      setBanner({
        kind: 'error',
        text: `Commit rejected: ${err instanceof Error ? err.message : 'Unknown error'}`,
      });
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  async function handleReject(proposalId: string, reason: string) {
    setBusy(true);
    setBanner(null);
    try {
      await api.rejectProposal(proposalId, { ...host, reason });
      setBanner({
        kind: 'success',
        text: `Proposal ${proposalId} rejected. Confirmed booking state remains unchanged.`,
      });
      await refresh();
    } catch (err) {
      setBanner({ kind: 'error', text: err instanceof Error ? err.message : 'Reject failed.' });
    } finally {
      setBusy(false);
    }
  }

  async function handleRunConcurrencyTest() {
    setBusy(true);
    setBanner(null);
    try {
      const res = await api.simulateConcurrency('CAB-02', 2);
      setConcurrencyResult(res);
      await refresh();
    } catch (err) {
      setBanner({ kind: 'error', text: err instanceof Error ? err.message : 'Concurrency test failed.' });
    } finally {
      setBusy(false);
    }
  }

  /** Runs one change, reports the outcome and reloads the state either way. */
  async function runChange(change: () => Promise<string>, failure: string) {
    setBusy(true);
    setBanner(null);
    try {
      setBanner({ kind: 'success', text: await change() });
    } catch (err) {
      setBanner({ kind: 'error', text: err instanceof Error ? err.message : failure });
    } finally {
      await refresh();
      setBusy(false);
    }
  }

  const handleSimulateStateChange = () =>
    runChange(async () => {
      const res = await api.simulateStateChange();
      return `Bookings moved from v${res.previousStateVersion} to v${res.stateVersion}. Now stale: ${
        res.staleProposalIds.join(', ') || 'none'
      }. Approving a stale proposal is refused.`;
    }, 'State change simulation failed.');

  const handleAssign = (guestId: string, cabId: string, pickupTime: string) =>
    runChange(async () => {
      await api.allocateSeat({ ...host, guestId, cabId, pickupTime });
      return `Assigned ${snapshot?.guests.find((g) => g.guestId === guestId)?.name ?? guestId} to ${cabId}.`;
    }, 'Assignment failed.');

  const handleRelease = (allocationId: string, guestName: string) =>
    runChange(async () => {
      await api.releaseAllocation(allocationId, host);
      return `Released ${guestName}. They need a new cab.`;
    }, 'Release failed.');

  return (
    <div className="min-h-screen bg-[#F6F5F0] text-[#172226]">
      {/* Top Header */}
      <header className="border-b border-stone-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <div>
            <div className="flex items-center gap-2.5">
              <span className="rounded-lg bg-teal-900 px-2.5 py-1 text-sm font-bold tracking-wider text-amber-200">
                KOHRA
              </span>
              <h1 className="text-lg font-semibold tracking-tight text-stone-900">
                Wedding Transportation Disruption & Replanning
              </h1>
            </div>
            <p className="mt-1 text-xs text-stone-500">
              AI proposes · Google OR-Tools optimizes · Guardrails validate · Host approves · Java Booking Service commits
            </p>
          </div>

          <button
            type="button"
            disabled={busy}
            onClick={handleLoadSampleData}
            className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 shadow-xs transition hover:bg-stone-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busy ? 'animate-spin' : ''}`} />
            Reset / Load Sample Data
          </button>
        </div>

        {/* Open Simulated-Data Disclosure (PRD Section 2.2) */}
        <div className="border-t border-teal-100 bg-teal-50/70 px-4 py-2 text-xs text-teal-950 sm:px-6">
          <div className="mx-auto flex max-w-7xl items-center gap-2">
            <Info className="h-4 w-4 shrink-0 text-teal-700" />
            <span>
              <strong>Simulated Data Notice:</strong>{' '}
              {snapshot?.weddingName ?? 'Winter Wedding MVP'} uses simulated train schedules and simulated cab vendors for reliable hackathon demonstration — not live railway or vendor APIs.
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6">
        {banner && (
          <div
            role="status"
            className={`flex items-center gap-2 rounded-lg border px-4 py-3 text-sm ${
              banner.kind === 'error'
                ? 'border-rose-300 bg-rose-50 text-rose-900'
                : 'border-emerald-300 bg-emerald-50 text-emerald-900'
            }`}
          >
            {banner.kind === 'error' ? (
              <AlertCircle className="h-4 w-4 shrink-0" />
            ) : (
              <CheckCircle2 className="h-4 w-4 shrink-0" />
            )}
            <span>{banner.text}</span>
          </div>
        )}

        {locked ? (
          <AccessTokenPrompt
            onSubmit={(token) => {
              setAccessToken(token);
              void refresh();
              void restoreOpenClarification();
            }}
          />
        ) : snapshot ? (
          <>
            <DashboardStats snapshot={snapshot} />

            <DisruptionIntake
              onSubmit={(message, weights) => submitDisruption({ message, weights })}
              onClarify={(eventId, clarificationReply) => submitDisruption({ eventId, clarificationReply })}
              loading={busy}
              lastResponse={lastIntake}
            />

            <HostAccess host={host} onChange={setHost} />

            {activeProposal && (
              <ProposalReview
                proposal={activeProposal}
                currentStateVersion={snapshot.stateVersion}
                busy={busy}
                onApproveAndCommit={handleApproveAndCommit}
                onReject={handleReject}
              />
            )}

            {snapshot.proposals.length > 0 && (
              <ProposalHistory
                proposals={snapshot.proposals}
                activeProposalId={activeProposal?.proposalId}
                currentStateVersion={snapshot.stateVersion}
                onSelect={setActiveProposal}
              />
            )}

            <CabFleetGrid snapshot={snapshot} busy={busy} onAssign={handleAssign} onRelease={handleRelease} />

            <AuditHistory
              events={audit}
              concurrencyResult={concurrencyResult}
              busy={busy}
              pendingProposalCount={snapshot.proposals.filter((p) => p.status === 'AWAITING_APPROVAL').length}
              onRunConcurrencyTest={handleRunConcurrencyTest}
              onSimulateStateChange={handleSimulateStateChange}
            />
          </>
        ) : (
          <div className="rounded-xl border border-stone-200 bg-white p-10 text-center text-sm text-stone-500">
            Loading Kohra operational state...
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
