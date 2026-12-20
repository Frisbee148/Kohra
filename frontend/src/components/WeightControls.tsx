import { SlidersHorizontal } from 'lucide-react';
import type { ObjectiveWeights } from '../types';

/** Backend defaults (agent-service ObjectiveWeights). */
export const BALANCED: ObjectiveWeights = {
  alpha_cost: 1,
  beta_waiting_time: 10,
  gamma_reassignment: 200,
  delta_inconvenience: 50,
};

export const PRESETS: Array<{ label: string; weights: ObjectiveWeights }> = [
  { label: 'Balanced', weights: BALANCED },
  { label: 'Minimize Cost', weights: { ...BALANCED, alpha_cost: 20 } },
  { label: 'Minimize Wait Time', weights: { ...BALANCED, beta_waiting_time: 500 } },
  { label: 'Minimize Reassignments', weights: { ...BALANCED, gamma_reassignment: 1000 } },
];

const SLIDERS: Array<{ key: keyof ObjectiveWeights; label: string; symbol: string; max: number; step: number }> = [
  { key: 'alpha_cost', label: 'Cost', symbol: 'α', max: 20, step: 0.5 },
  { key: 'beta_waiting_time', label: 'Waiting time', symbol: 'β', max: 500, step: 5 },
  { key: 'gamma_reassignment', label: 'Changing cabs', symbol: 'γ', max: 1000, step: 10 },
  { key: 'delta_inconvenience', label: 'Pickup inconvenience', symbol: 'δ', max: 500, step: 5 },
];

export function presetLabel(weights: ObjectiveWeights) {
  const match = PRESETS.find((p) => SLIDERS.every(({ key }) => p.weights[key] === weights[key]));
  return match?.label ?? 'Custom';
}

interface Props {
  weights: ObjectiveWeights;
  onChange: (weights: ObjectiveWeights) => void;
}

export function WeightControls({ weights, onChange }: Props) {
  const active = presetLabel(weights);
  return (
    <fieldset className="mt-3 rounded-lg border border-stone-200 bg-stone-50/60 p-3">
      <legend className="flex items-center gap-1.5 px-1 text-xs font-semibold uppercase tracking-wider text-stone-500">
        <SlidersHorizontal className="h-3.5 w-3.5 text-teal-700" />
        Planning Priorities
      </legend>
      <div className="flex flex-wrap gap-2">
        {PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            aria-pressed={active === preset.label}
            onClick={() => onChange(preset.weights)}
            className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
              active === preset.label
                ? 'border-teal-700 bg-teal-800 text-white'
                : 'border-stone-200 bg-white text-stone-700 hover:border-teal-300 hover:bg-teal-50'
            }`}
          >
            {preset.label}
          </button>
        ))}
      </div>
      <details className="mt-2">
        <summary className="cursor-pointer text-xs font-medium text-stone-600">
          Fine-tune weights {active === 'Custom' && <span className="text-teal-800">(custom)</span>}
        </summary>
        <div className="mt-2 grid gap-x-6 gap-y-2 sm:grid-cols-2">
          {SLIDERS.map(({ key, label, symbol, max, step }) => (
            <label key={key} className="block text-xs text-stone-600">
              <span className="flex justify-between">
                <span>
                  {label} <span className="font-mono text-stone-400">{symbol}</span>
                </span>
                <span className="font-mono text-stone-800">{weights[key]}</span>
              </span>
              <input
                type="range"
                aria-label={`${label} weight`}
                min={0}
                max={max}
                step={step}
                value={weights[key]}
                onChange={(e) => onChange({ ...weights, [key]: Number(e.target.value) })}
                className="mt-1 w-full accent-teal-800"
              />
            </label>
          ))}
        </div>
      </details>
      <p className="mt-2 text-[11px] text-stone-500">
        Priorities only rank plans that are already valid. Capacity, family grouping and budget always hold.
      </p>
    </fieldset>
  );
}
