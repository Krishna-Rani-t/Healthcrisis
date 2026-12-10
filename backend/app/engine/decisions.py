"""Human-in-the-loop decisions: approvals, rejections, quantity edits and the audit log.

Decisions are keyed by *stable* proposal / purchase-order IDs (hashes of each
record's natural key), so they survive every re-run of the analysis and are
re-applied to freshly generated recommendations.
"""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime

from app.engine.common import ACTION_LOG_LIMIT
from app.models import ProcurementRecommendation, ProcurementStatus, ProposalStatus, TransferProposal


def rescale_transfer(proposal: TransferProposal, quantity: int) -> TransferProposal:
    """Copy of ``proposal`` re-scaled to ``quantity`` units (days of stock are linear in units)."""
    quantity = max(1, min(quantity, proposal.max_quantity))
    if quantity == proposal.quantity:
        return proposal
    ratio = quantity / proposal.quantity
    recipient_gain = (proposal.recipient_days_of_stock_after - proposal.recipient_days_of_stock_before) * ratio
    donor_loss = (proposal.donor_days_of_stock_before - proposal.donor_days_of_stock_after) * ratio
    return proposal.model_copy(
        update={
            "quantity": quantity,
            "recipient_days_of_stock_after": round(proposal.recipient_days_of_stock_before + recipient_gain, 1),
            "donor_days_of_stock_after": round(proposal.donor_days_of_stock_before - donor_loss, 1),
            "stockout_days_prevented": round(max(0.0, recipient_gain), 1),
            "expiry_units_rescued": min(quantity, proposal.expiry_units_rescued),
        }
    )


class DecisionStore:
    """Remembers what authorised staff decided and keeps a bounded audit trail."""

    def __init__(self) -> None:
        self._transfer_status: dict[str, ProposalStatus] = {}
        self._transfer_quantity: dict[str, int] = {}
        self._procurement_status: dict[str, ProcurementStatus] = {}
        self._log: deque[str] = deque(maxlen=ACTION_LOG_LIMIT)

    def clear(self) -> None:
        self._transfer_status.clear()
        self._transfer_quantity.clear()
        self._procurement_status.clear()
        self._log.clear()

    @property
    def audit_log(self) -> list[str]:
        """Newest entry first."""
        return list(self._log)

    def record(self, message: str) -> None:
        stamp = datetime.now(UTC).strftime("%H:%M:%S UTC")
        self._log.appendleft(f"[{stamp}] {message}")

    def set_transfer_status(self, proposal_id: str, status: ProposalStatus) -> None:
        self._transfer_status[proposal_id] = status

    def set_transfer_quantity(self, proposal_id: str, quantity: int) -> None:
        self._transfer_quantity[proposal_id] = quantity

    def forget_transfer(self, proposal_id: str) -> None:
        """Drop decisions for a transfer that has been executed (its stock has moved)."""
        self._transfer_status.pop(proposal_id, None)
        self._transfer_quantity.pop(proposal_id, None)

    def set_procurement_status(self, rec_id: str, status: ProcurementStatus) -> None:
        self._procurement_status[rec_id] = status

    def apply_to_transfer(self, proposal: TransferProposal) -> TransferProposal:
        if proposal.id in self._transfer_quantity:
            proposal = rescale_transfer(proposal, self._transfer_quantity[proposal.id])
        if proposal.id in self._transfer_status:
            proposal = proposal.model_copy(update={"status": self._transfer_status[proposal.id]})
        return proposal

    def apply_to_procurement(self, rec: ProcurementRecommendation) -> ProcurementRecommendation:
        status = self._procurement_status.get(rec.id)
        return rec.model_copy(update={"status": status}) if status else rec
