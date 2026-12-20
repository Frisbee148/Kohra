import { KeyRound } from 'lucide-react';
import type { HostCredentials } from '../types';

interface Props {
  host: HostCredentials;
  onChange: (host: HostCredentials) => void;
}

/** One place for the host's identity: approvals, rejections and manual bookings all need it. */
export function HostAccess({ host, onChange }: Props) {
  return (
    <section
      aria-label="Host access"
      className="flex flex-wrap items-end gap-3 rounded-xl border border-stone-200 bg-white p-4 shadow-xs"
    >
      <p className="flex min-w-48 flex-1 items-center gap-2 text-xs text-stone-600">
        <KeyRound className="h-4 w-4 shrink-0 text-teal-700" />
        Approving, rejecting and changing bookings by hand all require the host.
      </p>
      <label className="text-[11px] font-medium text-stone-500">
        Host Actor
        <input
          type="text"
          value={host.hostActor}
          onChange={(e) => onChange({ ...host, hostActor: e.target.value })}
          className="mt-1 block w-48 rounded-md border border-stone-300 bg-white px-2.5 py-1.5 text-xs text-stone-900"
        />
      </label>
      <label className="text-[11px] font-medium text-stone-500">
        Host Auth Token
        <input
          type="password"
          autoComplete="off"
          value={host.authToken}
          onChange={(e) => onChange({ ...host, authToken: e.target.value })}
          className="mt-1 block w-48 rounded-md border border-stone-300 bg-white px-2.5 py-1.5 text-xs text-stone-900"
        />
      </label>
    </section>
  );
}
