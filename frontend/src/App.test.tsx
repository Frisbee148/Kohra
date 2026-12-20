import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { App } from './App';
import { UnauthenticatedError, type KohraApiClient } from './api';
import type { AuditEvent, BookingStateSnapshot, Proposal } from './types';

function makeSnapshot(overrides: Partial<BookingStateSnapshot> = {}): BookingStateSnapshot {
  return {
    weddingName: 'Sharma-Verma Winter Wedding (Simulated - New Delhi)',
    simulatedData: true,
    stateVersion: 1,
    hostBudget: 25000,
    trains: [
      {
        trainId: 'TR-12002',
        name: 'Bhopal Shatabdi Express',
        station: 'NDLS',
        scheduledArrival: '08:30',
        revisedArrival: '08:30',
        delayMinutes: 0,
        status: 'ON_TIME',
      },
    ],
    guests: [
      { guestId: 'G-01', name: 'Rajesh Sharma', trainId: 'TR-12002', groupId: 'GRP-SHARMA', child: false, guardianId: null, seatsRequired: 1 },
      { guestId: 'G-03', name: 'Aarav Sharma', trainId: 'TR-12002', groupId: 'GRP-SHARMA', child: true, guardianId: 'G-01', seatsRequired: 1 },
    ],
    cabs: [
      { cabId: 'CAB-01', label: 'Innova Crysta (Morning)', vendor: 'Simulated Delhi Cabs', capacity: 6, availableFrom: '08:00', availableUntil: '10:00', estimatedCost: 2800, pickupLocation: 'NDLS Gate 1', pickupInconvenienceScore: 1, simulated: true },
      { cabId: 'CAB-03', label: 'Innova Hycross (Midday)', vendor: 'Simulated Capital Fleet', capacity: 6, availableFrom: '09:30', availableUntil: '13:30', estimatedCost: 3000, pickupLocation: 'NDLS Gate 2', pickupInconvenienceScore: 2, simulated: true },
    ],
    allocations: [
      { allocationId: 'ALLOC-01', guestId: 'G-01', cabId: 'CAB-01', pickupTime: '08:45', seats: 1, status: 'CONFIRMED' },
      { allocationId: 'ALLOC-03', guestId: 'G-03', cabId: 'CAB-01', pickupTime: '08:45', seats: 1, status: 'CONFIRMED' },
    ],
    cabOccupiedSeats: { 'CAB-01': 2, 'CAB-03': 0 },
    proposals: [],
    ...overrides,
  };
}

const sampleProposal: Proposal = {
  proposalId: 'PROP-DEMO1',
  eventId: 'EVT-DEMO1',
  sourceStateVersion: 1,
  status: 'AWAITING_APPROVAL',
  trainId: 'TR-12002',
  delayMinutes: 150,
  revisedArrival: '11:00',
  solverStatus: 'OPTIMAL',
  proposedAssignments: [
    { guestId: 'G-01', cabId: 'CAB-03', pickupTime: '11:15', seats: 1 },
    { guestId: 'G-03', cabId: 'CAB-03', pickupTime: '11:15', seats: 1 },
  ],
  unassignedGuestIds: [],
  validationResult: {
    valid: true,
    checks: [
      { rule: 'CAB_CAPACITY', passed: true, detail: 'Zero cab capacity violations.' },
      { rule: 'GUARDIAN_CHILD_GROUPING', passed: true, detail: 'Guardian-child pairs preserved.' },
    ],
    reasons: [],
  },
  impactAnalysis: {
    booking_status: 'PROPOSED_NOT_COMMITTED',
    affected_guest_ids: ['G-01', 'G-03'],
    affected_cab_ids: ['CAB-01', 'CAB-03'],
    changed_assignments: [
      { guestId: 'G-01', guestName: 'Rajesh Sharma', fromCabId: 'CAB-01', toCabId: 'CAB-03', fromPickupTime: '08:45', toPickupTime: '11:15', changed: true },
      { guestId: 'G-03', guestName: 'Aarav Sharma', fromCabId: 'CAB-01', toCabId: 'CAB-03', fromPickupTime: '08:45', toPickupTime: '11:15', changed: true },
    ],
    untouched_guest_ids: [],
    before_estimated_cost: 2800,
    after_estimated_cost: 3000,
    before_avg_waiting_minutes: 15,
    after_avg_waiting_minutes: 15,
    hard_constraint_summary: [
      { rule: 'CAB_CAPACITY', passed: true, detail: 'Zero cab capacity violations.' },
    ],
    tradeoff_explanation: 'OR-Tools (OPTIMAL) reassigned 2 affected guests.',
  },
  approvedBy: null,
  createdAt: '2026-12-19T06:00:00Z',
  updatedAt: '2026-12-19T06:00:00Z',
  failureReason: null,
};

const sampleAudit: AuditEvent[] = [
  {
    auditId: 'AUD-0001',
    timestamp: '2026-12-19T06:00:00Z',
    eventType: 'SAMPLE_DATA_LOADED',
    stateVersion: 1,
    actor: 'SYSTEM',
    outcome: 'SUCCESS',
    message: 'Loaded simulated wedding dataset',
  },
];

function makeMockApi(overrides: Partial<KohraApiClient> = {}): KohraApiClient {
  return {
    getState: vi.fn().mockResolvedValue(makeSnapshot()),
    loadSampleData: vi.fn().mockResolvedValue(makeSnapshot()),
    getAudit: vi.fn().mockResolvedValue(sampleAudit),
    submitDisruption: vi.fn().mockResolvedValue({
      eventId: 'EVT-DEMO1',
      status: 'AWAITING_APPROVAL',
      extractedFacts: {
        raw_message: 'Bhopal Shatabdi delayed 150 mins',
        train_id: 'TR-12002',
        train_name: 'Bhopal Shatabdi Express',
        delay_minutes: 150,
        revised_arrival: '11:00',
        location: 'NDLS',
        mentioned_guests: [],
        needs_clarification: false,
        clarification_questions: [],
        extraction_source: 'deterministic-local',
      },
      proposal: sampleProposal,
      validation: sampleProposal.validationResult,
      impactAnalysis: sampleProposal.impactAnalysis,
    }),
    approveAndCommit: vi.fn().mockResolvedValue({
      proposal: { ...sampleProposal, status: 'APPROVED' },
      commit: { status: 'COMMITTED', newStateVersion: 2, message: 'Committed to v2' },
    }),
    rejectProposal: vi.fn().mockResolvedValue({ ...sampleProposal, status: 'REJECTED' }),
    simulateConcurrency: vi.fn().mockResolvedValue({
      cabId: 'CAB-02',
      seatsPerRequest: 2,
      results: [
        { request: 1, outcome: 'SUCCESS' },
        { request: 2, outcome: 'REJECTED', status: 409, error: { errorCode: 'CAPACITY_EXCEEDED', message: 'Cab full' } },
      ],
      cabOccupiedSeats: 4,
      stateVersion: 2,
    }),
    getDisruption: vi.fn().mockRejectedValue(new Error('not expected')),
    listOpenClarifications: vi.fn().mockResolvedValue([]),
    allocateSeat: vi.fn().mockResolvedValue({}),
    releaseAllocation: vi.fn().mockResolvedValue(undefined),
    simulateStateChange: vi.fn().mockResolvedValue({
      previousStateVersion: 1,
      stateVersion: 3,
      staleProposalIds: ['PROP-DEMO1'],
    }),
    ...overrides,
  };
}

describe('Kohra Coordinator Dashboard', () => {
  it('renders simulated data disclosure, KPI summary, cab cards, and audit log', async () => {
    const api = makeMockApi();
    render(<App api={api} />);

    expect(await screen.findByText(/Simulated Data Notice:/i)).toBeInTheDocument();
    expect(screen.getByText(/Bhopal Shatabdi Express/i)).toBeInTheDocument();
    expect(screen.getByText(/Innova Crysta \(Morning\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Aarav Sharma/i)).toBeInTheDocument();
    expect(screen.getByText(/Loaded simulated wedding dataset/i)).toBeInTheDocument();
  });

  it('submits a fog delay message, displays side-by-side proposal impact, and approves commit', async () => {
    const user = userEvent.setup();
    const api = makeMockApi();
    render(<App api={api} />);

    await screen.findByText(/Innova Crysta \(Morning\)/i);

    const textarea = screen.getByLabelText(/disruption message/i);
    await user.type(textarea, 'Bhopal Shatabdi Express delayed by 2 hours 30 minutes due to fog');
    await user.click(screen.getByRole('button', { name: /analyze & replan/i }));

    expect(await screen.findByText(/PROPOSED — NOT YET COMMITTED/i)).toBeInTheDocument();
    expect(screen.getByText(/PROP-DEMO1/i)).toBeInTheDocument();
    expect(screen.getByText(/Zero cab capacity violations/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /approve & commit/i }));
    await waitFor(() => {
      expect(api.approveAndCommit).toHaveBeenCalledWith(
        'PROP-DEMO1',
        expect.objectContaining({ expectedVersion: 1 }),
      );
    });
  });

  it('displays clarification questions when disruption message is ambiguous', async () => {
    const user = userEvent.setup();
    const api = makeMockApi({
      submitDisruption: vi.fn().mockResolvedValue({
        eventId: 'EVT-CLARIFY',
        status: 'NEEDS_CLARIFICATION',
        clarificationQuestions: ['Which train is affected?'],
        proposal: null,
      }),
    });
    render(<App api={api} />);
    await screen.findByText(/Innova Crysta \(Morning\)/i);

    await user.type(screen.getByLabelText(/disruption message/i), 'Fog delay on morning train');
    await user.click(screen.getByRole('button', { name: /analyze & replan/i }));

    expect(await screen.findByText(/Which train is affected\?/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/clarification reply/i)).toBeInTheDocument();
  });

  it('rejects a proposal without mutating booking state and runs concurrency demo', async () => {
    const user = userEvent.setup();
    const api = makeMockApi({
      getState: vi.fn().mockResolvedValue(makeSnapshot({ proposals: [sampleProposal] })),
    });
    render(<App api={api} />);

    // Once in the review panel, once in the history list
    expect(await screen.findAllByText(/PROP-DEMO1/i)).toHaveLength(2);
    await user.click(screen.getByRole('button', { name: /reject proposal/i }));
    await waitFor(() => {
      expect(api.rejectProposal).toHaveBeenCalledWith(
        'PROP-DEMO1',
        expect.objectContaining({ authToken: 'kohra-host-approve' }),
      );
    });

    await user.click(screen.getByRole('button', { name: /run 2x2-seat concurrency race/i }));
    expect(await screen.findByText(/CAPACITY_EXCEEDED/i)).toBeInTheDocument();
  });

  it('sends the chosen priorities with a disruption, from a preset or a slider', async () => {
    const user = userEvent.setup();
    const api = makeMockApi();
    render(<App api={api} />);
    await user.type(await screen.findByLabelText(/disruption message/i), 'Bhopal Shatabdi delayed 2 hours');

    await user.click(screen.getByRole('button', { name: 'Minimize Cost' }));
    await user.click(screen.getByRole('button', { name: /analyze & replan/i }));
    expect(api.submitDisruption).toHaveBeenLastCalledWith({
      message: 'Bhopal Shatabdi delayed 2 hours',
      weights: { alpha_cost: 20, beta_waiting_time: 10, gamma_reassignment: 200, delta_inconvenience: 50 },
    });

    fireEvent.change(screen.getByLabelText('Waiting time weight'), { target: { value: '250' } });
    expect(screen.getByRole('button', { name: 'Minimize Cost' })).toHaveAttribute('aria-pressed', 'false');
    await user.click(screen.getByRole('button', { name: /analyze & replan/i }));
    expect(api.submitDisruption).toHaveBeenLastCalledWith(
      expect.objectContaining({ weights: expect.objectContaining({ alpha_cost: 20, beta_waiting_time: 250 }) }),
    );
  });

  it('restores an unanswered clarification after a reload and continues it by event ID', async () => {
    const user = userEvent.setup();
    const api = makeMockApi({
      listOpenClarifications: vi
        .fn()
        .mockResolvedValue([{ eventId: 'EVT-OPEN', status: 'NEEDS_CLARIFICATION', originalMessage: 'Train late' }]),
      getDisruption: vi.fn().mockResolvedValue({
        eventId: 'EVT-OPEN',
        status: 'NEEDS_CLARIFICATION',
        originalMessage: 'Train late',
        clarificationQuestions: ['Which train is affected?'],
        proposal: null,
      }),
    });
    render(<App api={api} />);

    expect(await screen.findByText('Which train is affected?')).toBeInTheDocument();
    expect(screen.getByLabelText(/disruption message/i)).toHaveValue('Train late');
    await user.type(screen.getByLabelText(/clarification reply/i), 'Bhopal Shatabdi');
    await user.click(screen.getByRole('button', { name: /submit clarification/i }));
    expect(api.submitDisruption).toHaveBeenCalledWith({ eventId: 'EVT-OPEN', clarificationReply: 'Bhopal Shatabdi' });
  });

  it('follows a queued event until the worker has a proposal', async () => {
    const user = userEvent.setup();
    const api = makeMockApi({
      submitDisruption: vi.fn().mockResolvedValue({ eventId: 'EVT-Q', status: 'QUEUED', proposal: null }),
      getDisruption: vi
        .fn()
        .mockResolvedValueOnce({ eventId: 'EVT-Q', status: 'PROCESSING' })
        .mockResolvedValueOnce({ eventId: 'EVT-Q', status: 'AWAITING_APPROVAL', proposal: sampleProposal }),
    });
    render(<App api={api} queuePollMs={1} />);
    await user.type(await screen.findByLabelText(/disruption message/i), 'Bhopal Shatabdi delayed 2 hours');
    await user.click(screen.getByRole('button', { name: /analyze & replan/i }));

    expect(await screen.findByText(/PROPOSED — NOT YET COMMITTED/i)).toBeInTheDocument();
    expect(api.getDisruption).toHaveBeenCalledTimes(2);
  });

  it('lists, filters and compares earlier proposals', async () => {
    const user = userEvent.setup();
    const rejected: Proposal = {
      ...sampleProposal,
      proposalId: 'PROP-OLD',
      status: 'REJECTED',
      proposedAssignments: [{ guestId: 'G-01', cabId: 'CAB-01', pickupTime: '09:45', seats: 1 }],
    };
    const api = makeMockApi({
      getState: vi.fn().mockResolvedValue(makeSnapshot({ proposals: [rejected, sampleProposal] })),
    });
    render(<App api={api} />);

    await user.click(await screen.findByLabelText('Compare PROP-OLD'));
    await user.click(screen.getByLabelText('Compare PROP-DEMO1'));
    const comparison = screen.getByRole('table', { name: /comparison of two proposals/i });
    expect(within(comparison).getByText('CAB-01 · 09:45')).toBeInTheDocument();
    expect(within(comparison).getAllByText('CAB-03 · 11:15')).toHaveLength(2);

    await user.selectOptions(screen.getByLabelText('Status'), 'REJECTED');
    expect(screen.queryByLabelText('Compare PROP-DEMO1')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'View' }));
    expect(screen.getByText('REJECTED BY HOST')).toBeInTheDocument();
  });

  it('makes a waiting proposal stale in one click', async () => {
    const user = userEvent.setup();
    const api = makeMockApi({
      getState: vi
        .fn()
        .mockResolvedValueOnce(makeSnapshot({ proposals: [sampleProposal] }))
        .mockResolvedValue(makeSnapshot({ proposals: [sampleProposal], stateVersion: 3 })),
    });
    render(<App api={api} />);

    await user.click(await screen.findByRole('button', { name: /make proposal stale/i }));
    expect(await screen.findByText(/STALE — NO LONGER MATCHES/i)).toBeInTheDocument();
    expect(screen.getByText(/v1 to v3\. Now stale: PROP-DEMO1/i)).toBeInTheDocument();
  });

  it('releases a guest and assigns them to another cab with host credentials', async () => {
    const user = userEvent.setup();
    const initial = makeSnapshot();
    const released = makeSnapshot({ allocations: [initial.allocations[1]] });
    const api = makeMockApi({
      getState: vi.fn().mockResolvedValueOnce(initial).mockResolvedValue(released),
      allocateSeat: vi.fn().mockRejectedValue(new Error('Guest G-01 must travel in CAB-01 with G-03')),
    });
    render(<App api={api} />);

    await user.clear(await screen.findByLabelText('Host Auth Token'));
    await user.type(screen.getByLabelText('Host Auth Token'), 'secret');
    await user.click(screen.getByRole('button', { name: 'Release Rajesh Sharma from CAB-01' }));
    expect(api.releaseAllocation).toHaveBeenCalledWith('ALLOC-01', expect.objectContaining({ authToken: 'secret' }));

    await user.selectOptions(await screen.findByLabelText('Guest to assign to CAB-03'), 'Rajesh Sharma');
    fireEvent.change(screen.getByLabelText('Pickup time for CAB-03'), { target: { value: '11:15' } });
    const card = screen.getByLabelText('Guest to assign to CAB-03').closest('form')!;
    await user.click(within(card).getByRole('button', { name: 'Assign' }));
    expect(api.allocateSeat).toHaveBeenCalledWith(
      expect.objectContaining({ guestId: 'G-01', cabId: 'CAB-03', pickupTime: '11:15', authToken: 'secret' }),
    );
    expect(await screen.findByText(/must travel in CAB-01 with G-03/)).toBeInTheDocument();
  });

  it('asks for an access token when the deployment requires one', async () => {
    const user = userEvent.setup();
    const api = makeMockApi({
      getState: vi.fn().mockRejectedValueOnce(new UnauthenticatedError('token')).mockResolvedValue(makeSnapshot()),
    });
    render(<App api={api} />);
    await user.type(await screen.findByLabelText(/dashboard access token/i), 'abc');
    await user.click(screen.getByRole('button', { name: /continue/i }));
    expect(await screen.findByText(/Innova Crysta/i)).toBeInTheDocument();
    expect(sessionStorage.getItem('kohra.accessToken')).toBe('abc');
    sessionStorage.clear();
  });
});
