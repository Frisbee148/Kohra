import { Users, Car, AlertTriangle, Clock, ShieldCheck, IndianRupee } from 'lucide-react';
import type { BookingStateSnapshot } from '../types';

export function DashboardStats({ snapshot }: { snapshot: BookingStateSnapshot }) {
  const totalSeats = snapshot.cabs.reduce((sum, c) => sum + c.capacity, 0);
  const occupiedSeats = Object.values(snapshot.cabOccupiedSeats).reduce((sum, v) => sum + v, 0);
  const availableSeats = Math.max(0, totalSeats - occupiedSeats);
  const delayedTrains = snapshot.trains.filter((t) => t.delayMinutes > 0).length;
  const pendingProposals = snapshot.proposals.filter(
    (p) => p.status === 'AWAITING_APPROVAL' || p.status === 'PROPOSED',
  ).length;

  const cards = [
    {
      label: 'Total Guests',
      value: `${snapshot.guests.length}`,
      sub: `${snapshot.guests.filter((g) => g.child).length} child(ren) with guardians`,
      icon: Users,
      tone: 'text-slate-900',
    },
    {
      label: 'Fleet Capacity',
      value: `${occupiedSeats} / ${totalSeats}`,
      sub: `${availableSeats} seat(s) open across ${snapshot.cabs.length} cabs`,
      icon: Car,
      tone: 'text-teal-800',
    },
    {
      label: 'Delayed Trains',
      value: `${delayedTrains}`,
      sub: `of ${snapshot.trains.length} simulated arrivals`,
      icon: AlertTriangle,
      tone: delayedTrains > 0 ? 'text-amber-700' : 'text-emerald-700',
    },
    {
      label: 'Pending Proposals',
      value: `${pendingProposals}`,
      sub: 'Requires explicit host approval',
      icon: Clock,
      tone: pendingProposals > 0 ? 'text-amber-700' : 'text-slate-700',
    },
    {
      label: 'Host Budget Cap',
      value: `₹${snapshot.hostBudget.toLocaleString('en-IN')}`,
      sub: 'Hard constraint enforced',
      icon: IndianRupee,
      tone: 'text-slate-900',
    },
    {
      label: 'State Version',
      value: `v${snapshot.stateVersion}`,
      sub: 'Optimistic lock active',
      icon: ShieldCheck,
      tone: 'text-teal-800',
    },
  ];

  return (
    <section aria-label="Operational KPIs" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {cards.map((card) => {
        const Icon = card.icon;
        return (
          <div
            key={card.label}
            className="rounded-xl border border-stone-200/90 bg-white px-4 py-3.5 shadow-xs"
          >
            <div className="flex items-center justify-between text-xs font-medium text-stone-500">
              <span>{card.label}</span>
              <Icon className="h-4 w-4 text-stone-400" />
            </div>
            <div className={`mt-1.5 text-2xl font-semibold tracking-tight ${card.tone}`}>
              {card.value}
            </div>
            <p className="mt-1 text-xs text-stone-500">{card.sub}</p>
          </div>
        );
      })}
    </section>
  );
}
