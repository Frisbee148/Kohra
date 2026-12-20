export interface Train {
  trainId: string;
  name: string;
  station: string;
  scheduledArrival: string;
  revisedArrival: string;
  delayMinutes: number;
  status: string;
  lastUpdatedAt?: string | null;
}

export interface Guest {
  guestId: string;
  name: string;
  trainId: string;
  groupId: string;
  child: boolean;
  guardianId?: string | null;
  seatsRequired: number;
  /** Set when the guest no longer arrives with the train. */
  revisedArrival?: string | null;
}

export interface Cab {
  cabId: string;
  label: string;
  vendor: string;
  capacity: number;
  availableFrom: string;
  availableUntil: string;
  estimatedCost?: number | null;
  pickupLocation: string;
  pickupInconvenienceScore: number;
  simulated: boolean;
}

export interface Allocation {
  allocationId: string;
  guestId: string;
  cabId: string;
  pickupTime: string;
  seats: number;
  status: string;
}

export interface ProposedAssignment {
  guestId: string;
  cabId: string;
  pickupTime: string;
  seats: number;
}

export interface ValidationCheck {
  rule: string;
  passed: boolean;
  detail: string;
}

export interface ValidationResult {
  valid: boolean;
  checks: ValidationCheck[];
  reasons: string[];
}

export interface AssignmentChange {
  guestId: string;
  guestName: string;
  fromCabId?: string | null;
  toCabId: string;
  fromPickupTime?: string | null;
  toPickupTime: string;
  changed: boolean;
}

/** Same names as the backend's ObjectiveWeights. */
export interface ObjectiveWeights {
  alpha_cost: number;
  beta_waiting_time: number;
  gamma_reassignment: number;
  delta_inconvenience: number;
}

export interface DisruptionImpactAnalysis {
  booking_status: string;
  affected_guest_ids: string[];
  affected_cab_ids: string[];
  changed_assignments: AssignmentChange[];
  untouched_guest_ids: string[];
  before_estimated_cost: number | 'unavailable';
  after_estimated_cost: number | 'unavailable';
  before_avg_waiting_minutes: number | 'unavailable';
  after_avg_waiting_minutes: number | 'unavailable';
  hard_constraint_summary: ValidationCheck[];
  tradeoff_explanation: string;
  objective_weights?: ObjectiveWeights | null;
}

export interface Proposal {
  proposalId: string;
  eventId: string;
  sourceStateVersion: number;
  status: string;
  trainId: string;
  delayMinutes: number;
  revisedArrival: string;
  solverStatus: string;
  proposedAssignments: ProposedAssignment[];
  unassignedGuestIds: string[];
  validationResult: ValidationResult;
  impactAnalysis: DisruptionImpactAnalysis;
  approvedBy?: string | null;
  createdAt: string;
  updatedAt: string;
  failureReason?: string | null;
  expiresAt?: string | null;
  disruptionScope?: 'TRAIN' | 'GUESTS' | null;
}

export interface BookingStateSnapshot {
  weddingName: string;
  simulatedData: boolean;
  stateVersion: number;
  hostBudget: number;
  trains: Train[];
  guests: Guest[];
  cabs: Cab[];
  allocations: Allocation[];
  cabOccupiedSeats: Record<string, number>;
  proposals: Proposal[];
}

export interface ExtractedDisruption {
  raw_message: string;
  train_id?: string | null;
  train_name?: string | null;
  delay_minutes?: number | null;
  revised_arrival?: string | null;
  location?: string | null;
  mentioned_guests: string[];
  needs_clarification: boolean;
  clarification_questions: string[];
  extraction_source: string;
  scope?: 'TRAIN' | 'GUESTS';
}

export interface DisruptionIntakeResponse {
  eventId: string;
  status: string;
  extractedFacts?: ExtractedDisruption;
  clarificationQuestions?: string[];
  proposal?: Proposal | null;
  validation?: ValidationResult;
  impactAnalysis?: DisruptionImpactAnalysis;
  originalMessage?: string | null;
  agentRun?: {
    mode: 'live' | 'deterministic' | 'deterministic-fallback';
    toolCalls: Array<{ sequence: number; tool: string; outcome: string }>;
    summary?: string;
  };
  error?: string | null;
}

export interface DisruptionSession {
  eventId: string;
  status: string;
  originalMessage: string;
  updatedAt?: string;
}

export interface CommitOutcome {
  status: string;
  newStateVersion: number | null;
  message: string;
}

export interface StateChangeResult {
  previousStateVersion: number;
  stateVersion: number;
  staleProposalIds: string[];
}

export interface HostCredentials {
  hostActor: string;
  authToken: string;
}

export interface AuditEvent {
  auditId: string;
  timestamp: string;
  eventType: string;
  eventId?: string | null;
  proposalId?: string | null;
  stateVersion: number;
  actor: string;
  outcome: string;
  message: string;
  details?: Record<string, unknown>;
}

export interface ConcurrencyDemoResult {
  cabId: string;
  seatsPerRequest: number;
  results: Array<{
    request: number;
    outcome: 'SUCCESS' | 'REJECTED';
    status?: number;
    error?: { errorCode?: string; message?: string };
  }>;
  cabOccupiedSeats: number;
  stateVersion: number;
}
