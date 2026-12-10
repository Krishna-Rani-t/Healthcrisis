"""Smart resource redistribution.

Matches facilities holding surplus (especially stock that will expire unused)
with facilities facing predicted shortages. Every proposal must satisfy:

* an open (non-disrupted) road corridor between the two facilities;
* cold-chain continuity (donor, recipient and route) for refrigerated medicines;
* a donor safety floor: the donor keeps enough stock to cover its own lead time
  plus safety buffer, unless the units would expire unused anyway;
* arrival before (or within half a day of) the recipient's stockout;
* enough shelf life on arrival for the recipient to actually use the units.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from app.engine.common import (
    CRITICALITY_WEIGHT,
    MIN_TRANSFER_UNITS,
    PairKey,
    safe_days_of_stock,
    stable_id,
)
from app.models import (
    Batch,
    DecisionExplanation,
    Facility,
    Medicine,
    Route,
    SimulationParams,
    StockForecast,
    TransferConstraintCheck,
    TransferProposal,
)

RECIPIENT_RISKS = frozenset({"critical", "high", "moderate"})


class RouteIndex:
    """O(1) undirected corridor lookup that honours simulated disruptions."""

    def __init__(self, routes: list[Route], disrupted: list[str]) -> None:
        self._routes = {frozenset((r.from_facility_id, r.to_facility_id)): r for r in routes}
        self._disrupted = {frozenset(key.split("->", 1)) for key in disrupted}

    def usable(self, a: str, b: str) -> Route | None:
        key = frozenset((a, b))
        if key in self._disrupted:
            return None
        return self._routes.get(key)


@dataclass
class _WorkingState:
    """Mutable inventory snapshot updated as transfers are allocated."""

    batch_remaining: dict[str, int]
    pair_stock: dict[PairKey, int]
    unconsumable: dict[str, int]
    batches_by_pair: dict[PairKey, list[Batch]]

    def donor_available(self, pair: PairKey, floor_units: int) -> int:
        """Units a donor can release: spare above its floor, or doomed-to-expire stock."""
        spare = self.pair_stock.get(pair, 0) - floor_units
        doomed = sum(
            min(self.unconsumable.get(b.batch_id, 0), self.batch_remaining.get(b.batch_id, 0))
            for b in self.batches_by_pair.get(pair, [])
        )
        return max(spare, doomed, 0)


@dataclass(frozen=True)
class _Candidate:
    score: float
    donor: StockForecast
    batch: Batch
    route: Route


def _donor_floor(donor: StockForecast, params: SimulationParams) -> int:
    return math.ceil(donor.forecast_daily_demand * (donor.lead_time_days + params.safety_days))


def _recipient_shelf_cap(batch: Batch, route: Route, recipient: StockForecast) -> int:
    """Units the recipient can consume before this batch expires (1-day margin)."""
    shelf_on_arrival = batch.days_until_expiry - route.transit_days
    return math.floor(max(0.0, shelf_on_arrival - 1.0) * recipient.forecast_daily_demand)


def generate_redistribution_proposals(
    facilities: list[Facility],
    medicines: list[Medicine],
    batches: list[Batch],
    routes: list[Route],
    forecasts: list[StockForecast],
    unconsumable_by_batch: dict[str, int],
    params: SimulationParams,
) -> list[TransferProposal]:
    """Greedy, priority-ordered allocation of surplus to predicted shortages."""
    fac_by_id = {f.id: f for f in facilities}
    med_by_id = {m.id: m for m in medicines}
    route_index = RouteIndex(routes, params.disrupted_routes)

    batches_by_pair: dict[PairKey, list[Batch]] = defaultdict(list)
    for batch in batches:
        if batch.quantity > 0 and batch.days_until_expiry > 0:
            batches_by_pair[(batch.facility_id, batch.medicine_id)].append(batch)
    for pair_batches in batches_by_pair.values():
        # Doomed-to-expire units first, then earliest expiry (FEFO).
        pair_batches.sort(key=lambda b: (-unconsumable_by_batch.get(b.batch_id, 0), b.days_until_expiry))

    state = _WorkingState(
        batch_remaining={b.batch_id: b.quantity for bs in batches_by_pair.values() for b in bs},
        pair_stock={(fc.facility_id, fc.medicine_id): fc.on_hand_units for fc in forecasts},
        unconsumable=dict(unconsumable_by_batch),
        batches_by_pair=batches_by_pair,
    )

    forecasts_by_medicine: dict[str, list[StockForecast]] = defaultdict(list)
    for fc in forecasts:
        forecasts_by_medicine[fc.medicine_id].append(fc)

    recipients = sorted(
        (fc for fc in forecasts if fc.risk_level in RECIPIENT_RISKS),
        key=lambda fc: (
            fc.days_of_stock / CRITICALITY_WEIGHT[med_by_id[fc.medicine_id].criticality],
            fc.days_of_stock,
        ),
    )

    proposals: list[TransferProposal] = []
    for recipient in recipients:
        med = med_by_id[recipient.medicine_id]
        rec_fac = fac_by_id[recipient.facility_id]
        target_days = min(float(recipient.lead_time_days + params.safety_days), float(params.planning_horizon_days))
        needed = (
            math.ceil(target_days * recipient.forecast_daily_demand) - state.pair_stock[(recipient.facility_id, med.id)]
        )
        if needed <= 0:
            continue

        candidates = _rank_candidates(
            recipient, rec_fac, med, forecasts_by_medicine[med.id], fac_by_id, route_index, state, params, needed
        )
        for candidate in candidates:
            if needed <= 0:
                break
            proposal = _commit(candidate, recipient, rec_fac, fac_by_id, med, state, params, needed)
            if proposal is not None:
                proposals.append(proposal)
                needed -= proposal.quantity

    proposals.sort(key=lambda p: p.priority_score, reverse=True)
    return proposals


def _rank_candidates(
    recipient: StockForecast,
    rec_fac: Facility,
    med: Medicine,
    medicine_forecasts: list[StockForecast],
    fac_by_id: dict[str, Facility],
    route_index: RouteIndex,
    state: _WorkingState,
    params: SimulationParams,
    needed: int,
) -> list[_Candidate]:
    """Score every feasible (donor, batch) pair for one recipient."""
    candidates: list[_Candidate] = []
    for donor in medicine_forecasts:
        if donor.facility_id == recipient.facility_id:
            continue
        route = route_index.usable(donor.facility_id, recipient.facility_id)
        if route is None:
            continue
        donor_fac = fac_by_id[donor.facility_id]
        if med.cold_chain_required and not (
            donor_fac.has_cold_chain and rec_fac.has_cold_chain and route.cold_chain_capable
        ):
            continue
        if route.transit_days > max(1.0, recipient.days_of_stock + 0.5):
            continue  # would arrive too late to prevent the stockout
        donor_pair = (donor.facility_id, med.id)
        available = state.donor_available(donor_pair, _donor_floor(donor, params))
        if available < MIN_TRANSFER_UNITS:
            continue

        for batch in state.batches_by_pair.get(donor_pair, []):
            remaining = state.batch_remaining.get(batch.batch_id, 0)
            if batch.days_until_expiry - route.transit_days < med.min_usable_shelf_life_days:
                continue
            send_cap = min(remaining, available, needed, _recipient_shelf_cap(batch, route, recipient))
            if send_cap < MIN_TRANSFER_UNITS:
                continue
            rescued = min(send_cap, state.unconsumable.get(batch.batch_id, 0))
            score = (
                rescued * 3.0
                + send_cap * 1.2 * CRITICALITY_WEIGHT[med.criticality]
                + max(0.0, 15.0 - recipient.days_of_stock) * 4.0
                - route.distance_km * 0.08
                - route.transit_days * 6.0
            )
            candidates.append(_Candidate(score=score, donor=donor, batch=batch, route=route))

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates


def _commit(
    candidate: _Candidate,
    recipient: StockForecast,
    rec_fac: Facility,
    fac_by_id: dict[str, Facility],
    med: Medicine,
    state: _WorkingState,
    params: SimulationParams,
    needed: int,
) -> TransferProposal | None:
    """Re-check live capacity, then reserve units and build the proposal."""
    donor, batch, route = candidate.donor, candidate.batch, candidate.route
    donor_pair = (donor.facility_id, med.id)
    rec_pair = (recipient.facility_id, med.id)
    floor_units = _donor_floor(donor, params)

    max_qty = min(
        state.batch_remaining.get(batch.batch_id, 0),
        state.donor_available(donor_pair, floor_units),
        _recipient_shelf_cap(batch, route, recipient),
    )
    qty = min(needed, max_qty)
    if qty < MIN_TRANSFER_UNITS:
        return None

    donor_before = safe_days_of_stock(state.pair_stock[donor_pair], donor.forecast_daily_demand)
    rec_before = safe_days_of_stock(state.pair_stock[rec_pair], recipient.forecast_daily_demand)
    rescued = min(qty, state.unconsumable.get(batch.batch_id, 0))

    state.batch_remaining[batch.batch_id] -= qty
    state.pair_stock[donor_pair] -= qty
    state.pair_stock[rec_pair] += qty
    state.unconsumable[batch.batch_id] = state.unconsumable.get(batch.batch_id, 0) - rescued

    donor_after = safe_days_of_stock(state.pair_stock[donor_pair], donor.forecast_daily_demand)
    rec_after = safe_days_of_stock(state.pair_stock[rec_pair], recipient.forecast_daily_demand)
    shelf_on_arrival = batch.days_until_expiry - route.transit_days
    arrives_in_time = route.transit_days < max(0.25, rec_before)
    donor_fac = fac_by_id[donor.facility_id]

    notes = [
        f"Transit {route.transit_days:.1f}d ({route.distance_km:.0f} km) vs recipient runway {rec_before:.1f}d.",
        f"Batch {batch.batch_id} arrives with {shelf_on_arrival:.1f} days of shelf life left.",
        f"Donor keeps {donor_after:.1f} days of cover (own lead time {donor.lead_time_days}d + "
        f"{params.safety_days}d safety).",
    ]
    if med.cold_chain_required:
        notes.append("Refrigerated route and cold storage verified at both facilities.")

    constraints = TransferConstraintCheck(
        cold_chain_ok=True,
        donor_buffer_ok=state.pair_stock[donor_pair] >= floor_units or rescued == qty,
        arrives_before_stockout=arrives_in_time,
        post_transit_shelf_life_ok=shelf_on_arrival >= med.min_usable_shelf_life_days,
        route_available=True,
        notes=notes,
    )
    explanation = _explain_transfer(
        qty=qty,
        rescued=rescued,
        med=med,
        donor_fac=donor_fac,
        rec_fac=rec_fac,
        batch=batch,
        route=route,
        recipient=recipient,
        donor_before=donor_before,
        rec_before=rec_before,
        rec_after=rec_after,
        arrives_in_time=arrives_in_time,
    )
    return TransferProposal(
        id=stable_id("TRF", donor.facility_id, recipient.facility_id, med.id, batch.batch_id),
        from_facility_id=donor.facility_id,
        from_facility_name=donor_fac.name,
        to_facility_id=recipient.facility_id,
        to_facility_name=rec_fac.name,
        medicine_id=med.id,
        medicine_name=med.name,
        batch_id=batch.batch_id,
        quantity=qty,
        max_quantity=max_qty,
        distance_km=route.distance_km,
        transit_days=route.transit_days,
        donor_days_of_stock_before=donor_before,
        donor_days_of_stock_after=donor_after,
        recipient_days_of_stock_before=rec_before,
        recipient_days_of_stock_after=rec_after,
        expiry_units_rescued=rescued,
        stockout_days_prevented=round(max(0.0, rec_after - rec_before), 1),
        priority_score=round(candidate.score, 1),
        constraints=constraints,
        explanation=explanation,
    )


def _explain_transfer(
    *,
    qty: int,
    rescued: int,
    med: Medicine,
    donor_fac: Facility,
    rec_fac: Facility,
    batch: Batch,
    route: Route,
    recipient: StockForecast,
    donor_before: float,
    rec_before: float,
    rec_after: float,
    arrives_in_time: bool,
) -> DecisionExplanation:
    unit = med.unit
    donor_clause = (
        f"{donor_fac.name} holds surplus ({donor_before:.1f} days of cover), including {rescued} {unit} in "
        f"batch {batch.batch_id} that would expire in {batch.days_until_expiry} days before local use."
        if rescued
        else f"{donor_fac.name} holds surplus ({donor_before:.1f} days of cover) and can spare {qty} {unit} "
        "without breaching its own safety buffer."
    )
    courier = "cold-chain courier" if med.cold_chain_required else "regional medical shuttle"
    return DecisionExplanation(
        headline=f"Transfer {qty} {unit} of {med.name}: {donor_fac.name} -> {rec_fac.name}",
        why_summary=(
            f"{rec_fac.name} faces a predicted shortage ({rec_before:.1f} days left vs "
            f"{recipient.lead_time_days}-day supplier lead time). {donor_clause}"
        ),
        causal_factors=[
            f"Recipient demand {recipient.forecast_daily_demand:.2f} {unit}/day; cover rises "
            f"{rec_before:.1f}d -> {rec_after:.1f}d.",
            f"Batch {batch.batch_id} expires in {batch.days_until_expiry} days; {rescued} {unit} saved from waste.",
            f"Corridor {donor_fac.name} <-> {rec_fac.name}: {route.distance_km:.0f} km, "
            f"{route.transit_days:.1f} days in transit.",
        ],
        recommended_action=f"Approve dispatch of {qty} {unit} from batch {batch.batch_id} via {courier}.",
        expected_impact=(
            f"Extends {rec_fac.name} cover by +{max(0.0, rec_after - rec_before):.1f} days and avoids "
            f"${rescued * med.unit_cost:,.0f} of expiry loss."
        ),
        confidence_score=0.93 if arrives_in_time else 0.82,
    )
