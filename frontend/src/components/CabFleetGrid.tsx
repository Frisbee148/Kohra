import { TrainFront, MapPin, Clock, Shield, UserMinus } from 'lucide-react';
import type { BookingStateSnapshot, Guest } from '../types';
import { CabSeatControls } from './CabSeatControls';

interface Props {
  snapshot: BookingStateSnapshot;
  busy: boolean;
  onAssign: (guestId: string, cabId: string, pickupTime: string) => Promise<void>;
  onRelease: (allocationId: string, guestName: string) => Promise<void>;
}

export function CabFleetGrid({ snapshot, busy, onAssign, onRelease }: Props) {
  const guestsById = new Map<string, Guest>(snapshot.guests.map((g) => [g.guestId, g]));
  const allocatedIds = new Set(snapshot.allocations.map((a) => a.guestId));
  const unassignedGuests = snapshot.guests.filter((g) => !allocatedIds.has(g.guestId));

  return (
    <div className="space-y-6">
      {/* Trains strip */}
      <section className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-stone-600">
            <TrainFront className="h-4 w-4 text-teal-700" />
            Simulated Train Arrivals (NDLS)
          </h2>
          <span className="text-xs text-stone-500">Simulated schedule data</span>
        </div>
        <div className="grid gap-3 md:grid-cols-3">
          {snapshot.trains.map((train) => {
            const trainGuests = snapshot.guests.filter((g) => g.trainId === train.trainId);
            const delayed = train.delayMinutes > 0;
            return (
              <div
                key={train.trainId}
                className={`rounded-lg border p-3.5 ${
                  delayed
                    ? 'border-amber-300 bg-amber-50/60'
                    : 'border-stone-200 bg-stone-50/50'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-semibold text-stone-900">{train.name}</p>
                    <p className="text-xs text-stone-500">
                      {train.trainId} · {train.station} · {trainGuests.length} guest(s)
                    </p>
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
                      delayed
                        ? 'bg-amber-200/80 text-amber-900'
                        : 'bg-emerald-100 text-emerald-800'
                    }`}
                  >
                    {delayed ? `+${train.delayMinutes}m DELAYED` : 'ON TIME'}
                  </span>
                </div>
                <div className="mt-2.5 flex items-center gap-4 text-xs text-stone-700">
                  <span>
                    Scheduled: <strong>{train.scheduledArrival}</strong>
                  </span>
                  <span>
                    Revised:{' '}
                    <strong className={delayed ? 'text-amber-800' : 'text-stone-900'}>
                      {train.revisedArrival}
                    </strong>
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Cab Fleet Cards */}
      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-stone-600">
            Confirmed Cab Allocations (Authoritative Booking State)
          </h2>
          <span className="rounded-full bg-teal-50 px-2.5 py-0.5 text-xs font-medium text-teal-800">
            CONFIRMED STATE · v{snapshot.stateVersion}
          </span>
        </div>

        {unassignedGuests.length > 0 && (
          <p className="mb-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
            <strong>Without a cab:</strong> {unassignedGuests.map((g) => g.name).join(', ')}
          </p>
        )}

        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {snapshot.cabs.map((cab) => {
            const occupied = snapshot.cabOccupiedSeats[cab.cabId] ?? 0;
            const pct = Math.min(100, Math.round((occupied / cab.capacity) * 100));
            const cabAllocations = snapshot.allocations.filter((a) => a.cabId === cab.cabId);

            return (
              <div
                key={cab.cabId}
                className="flex flex-col justify-between rounded-xl border border-stone-200 bg-white p-4 shadow-xs"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <span className="text-xs font-mono font-semibold text-teal-700">
                        {cab.cabId}
                      </span>
                      <h3 className="font-semibold text-stone-900">{cab.label}</h3>
                      <p className="text-xs text-stone-500">{cab.vendor}</p>
                    </div>
                    <span className="rounded-md bg-stone-100 px-2 py-1 text-xs font-semibold text-stone-700">
                      {cab.estimatedCost != null
                        ? `₹${cab.estimatedCost.toLocaleString('en-IN')}`
                        : 'Cost N/A'}
                    </span>
                  </div>

                  {/* Seat Capacity Bar */}
                  <div className="mt-3">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-stone-600">Seat Occupancy</span>
                      <span
                        className={`font-semibold ${
                          occupied >= cab.capacity ? 'text-amber-700' : 'text-teal-800'
                        }`}
                      >
                        {occupied} / {cab.capacity} seats
                      </span>
                    </div>
                    <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-stone-100">
                      <div
                        className={`h-full rounded-full transition-all ${
                          occupied >= cab.capacity ? 'bg-amber-500' : 'bg-teal-600'
                        }`}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>

                  {/* Pickup & Window metadata */}
                  <div className="mt-3 flex flex-wrap gap-3 text-xs text-stone-600">
                    <span className="flex items-center gap-1">
                      <Clock className="h-3.5 w-3.5 text-stone-400" />
                      {cab.availableFrom}–{cab.availableUntil}
                    </span>
                    <span className="flex items-center gap-1">
                      <MapPin className="h-3.5 w-3.5 text-stone-400" />
                      {cab.pickupLocation}
                    </span>
                  </div>

                  {/* Assigned guests */}
                  <div className="mt-3.5 border-t border-stone-100 pt-3">
                    <p className="mb-2 text-xs font-medium text-stone-500">Assigned Guests</p>
                    {cabAllocations.length === 0 ? (
                      <p className="text-xs italic text-stone-400">Standby — no guests assigned</p>
                    ) : (
                      <ul className="space-y-1.5">
                        {cabAllocations.map((alloc) => {
                          const guest = guestsById.get(alloc.guestId);
                          return (
                            <li
                              key={alloc.allocationId}
                              className="flex items-center justify-between rounded-md bg-stone-50 px-2.5 py-1.5 text-xs"
                            >
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-medium text-stone-800">
                                  {guest ? guest.name : alloc.guestId}
                                </span>
                                {guest?.child && (
                                  <span
                                    title={`Child bound to guardian ${guest.guardianId}`}
                                    className="inline-flex items-center gap-0.5 rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-800"
                                  >
                                    <Shield className="h-2.5 w-2.5" />
                                    Child
                                  </span>
                                )}
                                {guest?.revisedArrival && (
                                  <span title="No longer arriving with the train"
                                    className="whitespace-nowrap rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                                    Own arrival {guest.revisedArrival}
                                  </span>
                                )}
                              </div>
                              <span className="flex items-center gap-1.5 whitespace-nowrap font-mono text-stone-500">
                                {alloc.pickupTime} · {alloc.seats}s
                                <button
                                  type="button"
                                  disabled={busy}
                                  aria-label={`Release ${guest?.name ?? alloc.guestId} from ${cab.cabId}`}
                                  title="Release this seat"
                                  onClick={() => onRelease(alloc.allocationId, guest?.name ?? alloc.guestId)}
                                  className="rounded p-1 text-stone-400 hover:bg-rose-100 hover:text-rose-700 disabled:opacity-50"
                                >
                                  <UserMinus className="h-3.5 w-3.5" />
                                </button>
                              </span>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                  <CabSeatControls
                    cab={cab}
                    freeSeats={cab.capacity - occupied}
                    unassignedGuests={unassignedGuests}
                    busy={busy}
                    onAssign={onAssign}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
