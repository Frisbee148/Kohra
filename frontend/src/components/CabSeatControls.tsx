import { useState } from 'react';
import { UserPlus } from 'lucide-react';
import type { Cab, Guest } from '../types';

interface Props {
  cab: Cab;
  freeSeats: number;
  unassignedGuests: Guest[];
  busy: boolean;
  onAssign: (guestId: string, cabId: string, pickupTime: string) => Promise<void>;
}

export function CabSeatControls({ cab, freeSeats, unassignedGuests, busy, onAssign }: Props) {
  const [guestId, setGuestId] = useState('');
  const [pickupTime, setPickupTime] = useState(cab.availableFrom);

  // The selected guest may have been assigned elsewhere since
  const selected = unassignedGuests.some((g) => g.guestId === guestId) ? guestId : '';

  if (unassignedGuests.length === 0 || freeSeats === 0) return null;

  return (
    <form
      className="mt-3 flex flex-wrap items-center gap-2 border-t border-stone-100 pt-3"
      onSubmit={(e) => {
        e.preventDefault();
        void onAssign(selected, cab.cabId, pickupTime);
      }}
    >
      <select
        aria-label={`Guest to assign to ${cab.cabId}`}
        value={selected}
        onChange={(e) => setGuestId(e.target.value)}
        className="min-w-0 flex-1 rounded-md border border-stone-300 bg-white px-2 py-1.5 text-xs"
      >
        <option value="">Assign a guest…</option>
        {unassignedGuests.map((g) => (
          <option key={g.guestId} value={g.guestId}>
            {g.name}
          </option>
        ))}
      </select>
      <input
        type="time"
        required
        aria-label={`Pickup time for ${cab.cabId}`}
        min={cab.availableFrom}
        max={cab.availableUntil}
        value={pickupTime}
        onChange={(e) => setPickupTime(e.target.value)}
        className="rounded-md border border-stone-300 bg-white px-2 py-1.5 text-xs"
      />
      <button
        type="submit"
        disabled={busy || !selected}
        className="inline-flex items-center gap-1 rounded-md bg-teal-800 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-teal-900 disabled:opacity-50"
      >
        <UserPlus className="h-3.5 w-3.5" />
        Assign
      </button>
    </form>
  );
}
