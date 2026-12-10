"""Context-aware decision logic for the supply assistant.

The same network analysis means different work for different people:

* a **facility pharmacist** needs to protect their own shelves (incoming stock,
  dispatches they must prepare, batches to dispense first);
* a **network coordinator** approves transfers and escalates shortages that no
  facility can cover;
* a **procurement officer** places and holds purchase orders.

``next_best_actions`` ranks concrete, ID-referenced actions for the caller's
role and (optional) facility. It is deterministic, so the same context always
yields the same advice, and it doubles as grounding for the Gemini prompt.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from app.engine.common import InvalidActionError, plural
from app.models import AssistantContext, AssistantRole, NetworkAnalysisResponse

ROLE_LABEL: Final[dict[AssistantRole, str]] = {
    "facility_pharmacist": "facility pharmacist",
    "network_coordinator": "network supply coordinator",
    "procurement_officer": "procurement officer",
}
MAX_ACTIONS: Final = 5

# Priority bands (higher = more urgent). Within a band, items are ordered by days of cover,
# expiry date or the engine's transfer priority score.
PRIORITY_UNCOVERED_SHORTAGE: Final = 250.0
PRIORITY_OWN_SHORTAGE: Final = 200.0
PRIORITY_PENDING_TRANSFER: Final = 150.0
PRIORITY_OUTBOUND_DISPATCH: Final = 120.0
PRIORITY_EXPIRING_BATCH: Final = 100.0
PRIORITY_HOLD_PURCHASE: Final = 50.0
PRIORITY_BUDGET_CHECK: Final = 10.0
SCORE_TIEBREAK_SCALE: Final = 1000.0
_URGENCY_WEIGHT: Final = {"emergency": 300.0, "scheduled": 200.0, "monitor": 100.0}
_RISK_SHORTAGE: Final = frozenset({"critical", "high"})


@dataclass(frozen=True)
class ResolvedContext:
    """Validated caller context with display names resolved."""

    role: AssistantRole
    facility_id: str | None = None
    facility_name: str | None = None

    @property
    def label(self) -> str:
        role = ROLE_LABEL[self.role]
        return f"{role} at {self.facility_name}" if self.facility_name else f"{role} (whole network)"

    def in_scope(self, *facility_ids: str) -> bool:
        return self.facility_id is None or self.facility_id in facility_ids


@dataclass(frozen=True)
class Action:
    """One recommended action, referencing the record it is grounded on."""

    priority: float
    text: str
    ref: str


def resolve_context(context: AssistantContext | None, analysis: NetworkAnalysisResponse) -> ResolvedContext:
    """Validate the caller's facility against the active scenario."""
    context = context or AssistantContext()
    if context.facility_id is None:
        return ResolvedContext(role=context.role)
    names = {f.facility_id: f.facility_name for f in analysis.facilities}
    if context.facility_id not in names:
        raise InvalidActionError(f"Unknown facility_id for this scenario: {context.facility_id}")
    return ResolvedContext(context.role, context.facility_id, names[context.facility_id])


def _pharmacist_actions(analysis: NetworkAnalysisResponse, ctx: ResolvedContext) -> list[Action]:
    actions: list[Action] = []
    active = [p for p in analysis.transfer_proposals if p.status != "rejected"]
    pos = {(po.facility_id, po.medicine_id): po for po in analysis.procurement_recommendations}
    for fc in analysis.forecasts:
        if fc.risk_level not in _RISK_SHORTAGE or not ctx.in_scope(fc.facility_id):
            continue
        urgency = PRIORITY_OWN_SHORTAGE - fc.days_of_stock
        inbound = [p for p in active if (p.to_facility_id, p.medicine_id) == (fc.facility_id, fc.medicine_id)]
        po = pos.get((fc.facility_id, fc.medicine_id))
        if inbound:
            best = inbound[0]
            verb = "Confirm receipt of" if best.status == "approved" else "Request approval for"
            actions.append(
                Action(
                    urgency,
                    f"{verb} {best.id}: {best.quantity} x {fc.medicine_name} from {best.from_facility_name} "
                    f"({best.transit_days}d transit). Only {fc.days_of_stock} days of stock left at "
                    f"{fc.facility_name}.",
                    best.id,
                )
            )
        elif po is not None:
            actions.append(
                Action(
                    urgency,
                    f"Escalate {po.id}: no facility can spare {fc.medicine_name}; order {po.recommended_order_qty} "
                    f"units ({fc.days_of_stock} days left, {fc.lead_time_days}-day lead time).",
                    po.id,
                )
            )
        else:
            actions.append(
                Action(
                    urgency,
                    f"Ration and monitor {fc.medicine_name} at {fc.facility_name}: {fc.days_of_stock} days left and "
                    "no transfer or order yet covers the gap.",
                    f"{fc.facility_id}:{fc.medicine_id}",
                )
            )
    for p in active:
        if ctx.facility_id is not None and p.from_facility_id == ctx.facility_id:
            actions.append(
                Action(
                    PRIORITY_OUTBOUND_DISPATCH + p.priority_score / SCORE_TIEBREAK_SCALE,
                    f"Prepare dispatch for {p.id}: pack {p.quantity} x {p.medicine_name} from batch {p.batch_id} "
                    f"for {p.to_facility_name}.",
                    p.id,
                )
            )
    for e in analysis.expiry_risks:
        if e.unconsumable_surplus_units > 0 and ctx.in_scope(e.facility_id):
            actions.append(
                Action(
                    PRIORITY_EXPIRING_BATCH - e.days_until_expiry / 10,
                    f"Dispense batch {e.batch_id} ({e.medicine_name}) first and release {e.unconsumable_surplus_units} "
                    f"surplus units before it expires in {e.days_until_expiry} days.",
                    e.batch_id,
                )
            )
    return actions


def _coordinator_actions(analysis: NetworkAnalysisResponse, ctx: ResolvedContext) -> list[Action]:
    actions: list[Action] = []
    pending = [
        p
        for p in analysis.transfer_proposals
        if p.status == "pending" and ctx.in_scope(p.from_facility_id, p.to_facility_id)
    ]
    for p in pending:
        rescue = f", rescuing {plural(p.expiry_units_rescued, 'expiring unit')}" if p.expiry_units_rescued else ""
        actions.append(
            Action(
                PRIORITY_PENDING_TRANSFER + p.priority_score / SCORE_TIEBREAK_SCALE,
                f"Approve {p.id}: {p.quantity} x {p.medicine_name}, {p.from_facility_name} -> {p.to_facility_name} "
                f"(cover {p.recipient_days_of_stock_before}d -> {p.recipient_days_of_stock_after}d{rescue}).",
                p.id,
            )
        )
    covered = {(p.to_facility_id, p.medicine_id) for p in analysis.transfer_proposals if p.status != "rejected"}
    pos = {(po.facility_id, po.medicine_id): po for po in analysis.procurement_recommendations}
    for fc in analysis.forecasts:
        key = (fc.facility_id, fc.medicine_id)
        if fc.risk_level in _RISK_SHORTAGE and key not in covered and ctx.in_scope(fc.facility_id):
            po = pos.get(key)
            follow_up = f"fast-track {po.id}" if po else "find an emergency supplier"
            actions.append(
                Action(
                    PRIORITY_UNCOVERED_SHORTAGE - fc.days_of_stock,
                    f"Escalate {fc.medicine_name} at {fc.facility_name}: {fc.days_of_stock} days left and no network "
                    f"surplus can reach it in time; {follow_up}.",
                    po.id if po else f"{fc.facility_id}:{fc.medicine_id}",
                )
            )
    return actions


def _procurement_actions(analysis: NetworkAnalysisResponse, ctx: ResolvedContext) -> list[Action]:
    actions: list[Action] = []
    pending = [
        po for po in analysis.procurement_recommendations if po.status == "pending" and ctx.in_scope(po.facility_id)
    ]
    for po in pending:
        when = "today" if po.order_by_day == 0 else f"within {po.order_by_day} days"
        actions.append(
            Action(
                _URGENCY_WEIGHT[po.urgency] - po.order_by_day,
                f"{po.urgency.capitalize()}: place {po.id} {when} - {po.recommended_order_qty} x {po.medicine_name} "
                f"for {po.facility_name} (${po.estimated_cost:,.2f}).",
                po.id,
            )
        )
    ordered = {(po.facility_id, po.medicine_id) for po in analysis.procurement_recommendations}
    for p in analysis.transfer_proposals:
        key = (p.to_facility_id, p.medicine_id)
        if p.status != "rejected" and key not in ordered and ctx.in_scope(p.to_facility_id):
            actions.append(
                Action(
                    PRIORITY_HOLD_PURCHASE,
                    f"Hold purchasing {p.medicine_name} for {p.to_facility_name}: transfer {p.id} closes the gap "
                    "at no purchase cost.",
                    p.id,
                )
            )
    if pending:
        total = sum(po.estimated_cost for po in pending)
        actions.append(
            Action(
                PRIORITY_BUDGET_CHECK, f"Budget check: ${total:,.2f} across {len(pending)} pending orders.", "budget"
            )
        )
    return actions


_BUILDERS = {
    "facility_pharmacist": _pharmacist_actions,
    "network_coordinator": _coordinator_actions,
    "procurement_officer": _procurement_actions,
}


def next_best_actions(
    analysis: NetworkAnalysisResponse, ctx: ResolvedContext, limit: int = MAX_ACTIONS
) -> list[Action]:
    """Highest-priority actions for this persona, most urgent first."""
    actions = _BUILDERS[ctx.role](analysis, ctx)
    actions.sort(key=lambda a: a.priority, reverse=True)
    return actions[:limit]
