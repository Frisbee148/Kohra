import { useEffect, useState } from 'react';
import { CloudFog, Send, HelpCircle, Sparkles } from 'lucide-react';
import type { DisruptionIntakeResponse, ObjectiveWeights } from '../types';
import { BALANCED, WeightControls } from './WeightControls';

const DEMO_PRESETS = [
  {
    label: 'Fog Delay: Bhopal Shatabdi (+2h 30m)',
    text: 'Dense winter fog near Agra: Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes arriving at NDLS.',
  },
  {
    label: 'One Family Missed the Train',
    text: "Rajesh Sharma's family missed the Bhopal Shatabdi and is arriving at 13:00.",
  },
  {
    label: 'Ambiguous Alert (Clarification)',
    text: 'Heavy fog reported around Delhi, morning train is running late.',
  },
  {
    label: 'Severe Delay (Infeasible Window)',
    text: 'Extreme winter fog: Bhopal Shatabdi Express (TR-12002) is now arriving at 22:00 at NDLS.',
  },
];

interface Props {
  onSubmit: (message: string, weights: ObjectiveWeights) => Promise<void>;
  onClarify: (eventId: string, reply: string) => Promise<void>;
  loading: boolean;
  lastResponse: DisruptionIntakeResponse | null;
}

export function DisruptionIntake({ onSubmit, onClarify, loading, lastResponse }: Props) {
  const [message, setMessage] = useState('');
  const [clarificationReply, setClarificationReply] = useState('');
  const [weights, setWeights] = useState(BALANCED);

  const needsClarification = lastResponse?.status === 'NEEDS_CLARIFICATION';

  // After a page reload the unanswered conversation comes back from the server, with its message
  const restoredMessage = lastResponse?.originalMessage;
  useEffect(() => {
    if (restoredMessage) setMessage((current) => current || restoredMessage);
  }, [restoredMessage]);

  async function handleInitialSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!message.trim()) return;
    setClarificationReply('');
    await onSubmit(message.trim(), weights);
  }

  async function handleClarificationSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!clarificationReply.trim() || !lastResponse) return;
    await onClarify(lastResponse.eventId, clarificationReply.trim());
    setClarificationReply('');
  }

  return (
    <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold text-stone-900">
            <CloudFog className="h-5 w-5 text-teal-700" />
            Natural-Language Disruption Intake
          </h2>
          <p className="mt-0.5 text-xs text-stone-500">
            Paste a winter train delay update. Kohra extracts facts, runs Google OR-Tools optimization, and validates every hard constraint before asking for your approval.
          </p>
        </div>
      </div>

      {/* Quick Demo Presets */}
      <div className="mt-3 flex flex-wrap gap-2">
        {DEMO_PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            onClick={() => setMessage(preset.text)}
            className="inline-flex items-center gap-1 rounded-full border border-stone-200 bg-stone-50 px-3 py-1 text-xs font-medium text-stone-700 transition hover:border-teal-300 hover:bg-teal-50 hover:text-teal-900"
          >
            <Sparkles className="h-3 w-3 text-teal-600" />
            {preset.label}
          </button>
        ))}
      </div>

      <form onSubmit={handleInitialSubmit} className="mt-3 space-y-3">
        <div>
          <label
            htmlFor="disruption-message"
            className="mb-1 block text-xs font-semibold uppercase tracking-wider text-stone-500"
          >
            Disruption Message
          </label>
          <textarea
            id="disruption-message"
            aria-label="Disruption Message"
            rows={3}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            placeholder="e.g., Dense winter fog: Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes arriving at NDLS."
            className="w-full rounded-lg border border-stone-300 bg-stone-50/40 px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:border-teal-600 focus:bg-white focus:outline-none"
          />
        </div>
        <WeightControls weights={weights} onChange={setWeights} />
        <div className="flex items-center justify-end gap-2">
          <button
            type="submit"
            disabled={loading || !message.trim()}
            className="inline-flex items-center gap-2 rounded-lg bg-teal-800 px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-teal-900 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            {loading ? 'Analyzing & Optimizing...' : 'Analyze & Replan'}
          </button>
        </div>
      </form>

      {/* Extracted Facts Preview */}
      {lastResponse?.extractedFacts && (
        <div className="mt-4 rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-semibold uppercase tracking-wider text-stone-600">
              Extracted Structured Facts
            </span>
            <span className="font-mono text-[11px] text-stone-500">
              source: {lastResponse.extractedFacts.extraction_source}
              {lastResponse.agentRun && ` · planning: ${lastResponse.agentRun.mode}`}
              {lastResponse.agentRun && lastResponse.agentRun.toolCalls.length > 0 &&
                ` (${lastResponse.agentRun.toolCalls.length} tool calls)`}
            </span>
          </div>
          <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div>
              <span className="text-stone-500">Train:</span>{' '}
              <strong className="text-stone-900">
                {lastResponse.extractedFacts.train_id ?? 'Unresolved'}
              </strong>
            </div>
            <div>
              <span className="text-stone-500">Delay:</span>{' '}
              <strong className="text-stone-900">
                {lastResponse.extractedFacts.delay_minutes != null
                  ? `${lastResponse.extractedFacts.delay_minutes} min`
                  : 'Unresolved'}
              </strong>
            </div>
            <div>
              <span className="text-stone-500">Revised Arrival:</span>{' '}
              <strong className="text-stone-900">
                {lastResponse.extractedFacts.revised_arrival ?? 'Unresolved'}
              </strong>
            </div>
            <div>
              <span className="text-stone-500">Station:</span>{' '}
              <strong className="text-stone-900">
                {lastResponse.extractedFacts.location ?? 'Unknown'}
              </strong>
            </div>
          </div>
          {lastResponse.extractedFacts.scope === 'GUESTS' && (
            <p className="mt-2 text-stone-700">
              Affects only: <strong>{lastResponse.extractedFacts.mentioned_guests.join(', ')}</strong>
            </p>
          )}
          {lastResponse.agentRun?.summary && (
            <p className="mt-2 text-stone-600">Agent note: {lastResponse.agentRun.summary}</p>
          )}
        </div>
      )}

      {/* Clarification Box */}
      {needsClarification && lastResponse?.clarificationQuestions && (
        <div className="mt-4 rounded-lg border border-amber-300 bg-amber-50 p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-amber-900">
            <HelpCircle className="h-4 w-4" />
            Clarification Required Before Optimization
          </div>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-amber-900">
            {lastResponse.clarificationQuestions.map((q) => (
              <li key={q}>{q}</li>
            ))}
          </ul>
          <form onSubmit={handleClarificationSubmit} className="mt-3 flex flex-col gap-2 sm:flex-row">
            <input
              type="text"
              aria-label="Clarification Reply"
              value={clarificationReply}
              onChange={(e) => setClarificationReply(e.target.value)}
              placeholder="e.g., It is Bhopal Shatabdi Express (TR-12002), delayed by 2 hours 30 minutes."
              className="flex-1 rounded-lg border border-amber-300 bg-white px-3 py-2 text-sm text-stone-900 focus:border-teal-600 focus:outline-none"
            />
            <button
              type="submit"
              disabled={loading || !clarificationReply.trim()}
              className="rounded-lg bg-amber-700 px-4 py-2 text-sm font-semibold text-white hover:bg-amber-800 disabled:opacity-50"
            >
              Submit Clarification
            </button>
          </form>
        </div>
      )}
    </section>
  );
}
