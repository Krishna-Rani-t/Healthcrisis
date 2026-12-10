"""Deterministic, keyword-routed answers built only from the analysis data.

Used when Gemini is not configured or unavailable, so the assistant always works
offline and always gives the same answer for the same question and context.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from app.models import CopilotResponse, NetworkAnalysisResponse
from app.services.assistant import ResolvedContext, next_best_actions

MAX_ANSWER_ITEMS: Final = 5
_GENERIC_WORDS = frozenset(
    {
        "facility",
        "medicine",
        "clinic",
        "hospital",
        "medical",
        "center",
        "centre",
        "community",
        "rural",
        "district",
        "central",
        "depot",
        "hub",
        "the",
        "and",
        "pack",
        "vial",
        "units",
    }
)

_INTENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("next_actions", ("next", "priorit", "brief me", "should i do", "focus", "to do", "todo", "my tasks")),
    ("summary", ("summary", "summar", "overview", "big picture", "overall")),
    ("expiry", ("expir", "waste", "fefo", "spoil", "shelf")),
    ("transfer", ("transfer", "redistribut", "move", "ship", "donor", "surplus", "send")),
    ("procurement", ("order", "buy", "purchase", "procure", "supplier", "cost")),
    ("stockout", ("stockout", "stock out", "run out", "running out", "shortage", "critical", "risk", "why")),
)


def _detect_intent(question: str) -> str:
    q = question.lower()
    for intent, keywords in _INTENTS:
        if any(k in q for k in keywords):
            return intent
    return "next_actions"  # no explicit topic: tell this person what to do next


def _name_terms(name: str) -> set[str]:
    """Distinctive lower-case terms for fuzzy entity matching ("Facility A (Metro General)")."""
    lowered = name.lower()
    terms = {lowered.split("(")[0].strip()}
    terms.update(t for t in re.findall(r"[a-z][a-z0-9-]{3,}", lowered) if t not in _GENERIC_WORDS)
    return {t for t in terms if t}


def _mentions(question: str, names: Iterable[str]) -> set[str]:
    q = question.lower()
    return {name for name in names if any(term in q for term in _name_terms(name))}


@dataclass(frozen=True)
class _Scope:
    """Entities the question (or the caller's own facility) narrows the answer to."""

    facilities: frozenset[str]
    medicines: frozenset[str]

    def covers(self, facility_names: Iterable[str], medicine: str) -> bool:
        facility_ok = not self.facilities or bool(self.facilities.intersection(facility_names))
        return facility_ok and (not self.medicines or medicine in self.medicines)


# Each handler returns (header, lines, grounded ids).
_Answer = tuple[str, list[str], list[str]]


def _answer_next_actions(analysis: NetworkAnalysisResponse, ctx: ResolvedContext, question: str) -> _Answer:
    explicit = _mentions(question, {f.facility_name for f in analysis.facilities})
    if explicit and ctx.facility_name not in explicit:  # "what should North Valley do next?"
        name = sorted(explicit)[0]
        fid = next(f.facility_id for f in analysis.facilities if f.facility_name == name)
        ctx = ResolvedContext(ctx.role, fid, name)
    actions = next_best_actions(analysis, ctx)
    lines = [f"- {a.text}" for a in actions] or [
        "- Nothing urgent: stock is balanced for your scope. Review the expiry watch weekly."
    ]
    return f"Next best actions for the {ctx.label}:", lines, [a.ref for a in actions]


def _answer_stockout(analysis: NetworkAnalysisResponse, scope: _Scope) -> _Answer:
    items = sorted(
        (
            f
            for f in analysis.forecasts
            if f.risk_level in ("critical", "high", "moderate") and scope.covers([f.facility_name], f.medicine_name)
        ),
        key=lambda f: f.days_of_stock,
    )[:MAX_ANSWER_ITEMS]
    lines = [f"- {f.explanation.headline}. {f.explanation.why_summary}" for f in items]
    return "Predicted stockout risks:", lines, [f"{f.facility_id}:{f.medicine_id}" for f in items]


def _answer_expiry(analysis: NetworkAnalysisResponse, scope: _Scope) -> _Answer:
    items = [e for e in analysis.expiry_risks if scope.covers([e.facility_name], e.medicine_name)][:MAX_ANSWER_ITEMS]
    lines = [f"- {e.batch_id} ({e.medicine_name}, {e.facility_name}): {e.recommended_action}" for e in items]
    return "Expiry risks (FEFO simulation):", lines, [e.batch_id for e in items]


def _answer_transfer(analysis: NetworkAnalysisResponse, scope: _Scope) -> _Answer:
    items = [
        p
        for p in analysis.transfer_proposals
        if scope.covers([p.from_facility_name, p.to_facility_name], p.medicine_name)
    ][:MAX_ANSWER_ITEMS]
    lines = [f"- {p.id} [{p.status}]: {p.explanation.headline}. {p.explanation.expected_impact}" for p in items]
    return "Recommended redistribution (requires authorised approval):", lines, [p.id for p in items]


def _answer_procurement(analysis: NetworkAnalysisResponse, scope: _Scope) -> _Answer:
    items = [po for po in analysis.procurement_recommendations if scope.covers([po.facility_name], po.medicine_name)][
        :MAX_ANSWER_ITEMS
    ]
    lines = [f"- {po.id} [{po.urgency}]: {po.explanation.headline} (${po.estimated_cost:,.2f})." for po in items]
    return "Procurement plan:", lines, [po.id for po in items]


_TOPIC_HANDLERS = {
    "stockout": _answer_stockout,
    "expiry": _answer_expiry,
    "transfer": _answer_transfer,
    "procurement": _answer_procurement,
}


def rules_answer(
    question: str, analysis: NetworkAnalysisResponse, ctx: ResolvedContext | None = None
) -> CopilotResponse:
    """Keyword-routed answer built only from analysis data, scoped to the caller's context.

    A facility named in the question wins; otherwise the caller's own facility (if any)
    scopes the answer.
    """
    ctx = ctx or ResolvedContext(role="network_coordinator")
    intent = _detect_intent(question)
    if intent == "next_actions":
        header, lines, grounded = _answer_next_actions(analysis, ctx, question)
    elif intent == "summary":
        header, lines, grounded = "Network summary:", [f"- {item}" for item in analysis.executive_brief], []
    else:
        facilities = _mentions(question, {f.facility_name for f in analysis.facilities})
        if not facilities and ctx.facility_name:
            facilities = {ctx.facility_name}
        scope = _Scope(frozenset(facilities), frozenset(_mentions(question, {m.name for m in analysis.medicines})))
        header, lines, grounded = _TOPIC_HANDLERS[intent](analysis, scope)
    if not lines:
        lines = ["- Nothing in the current analysis matches that question. Try naming a facility or medicine."]
    return CopilotResponse(
        answer="\n".join([header, *lines]), source="rules", grounded_on=grounded, context_label=ctx.label
    )
