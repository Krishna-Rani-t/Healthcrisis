"""Simulated physical stock movement for executed transfers."""

from __future__ import annotations

from app.engine.common import InvalidActionError
from app.models import Batch, TransferProposal


def received_batch_id(proposal: TransferProposal) -> str:
    """ID of the batch created at the recipient (unique per source batch and destination)."""
    return f"{proposal.batch_id}@{proposal.to_facility_id}"


def dispatch_transfer(batches: list[Batch], proposal: TransferProposal) -> None:
    """Move ``proposal.quantity`` units from the donor batch into a batch at the recipient.

    The received batch keeps the source expiry minus transit time. Repeated
    dispatches from the same batch to the same facility merge into one batch.
    Raises ``InvalidActionError`` when the donor batch no longer holds enough units.
    """
    source = next(
        (b for b in batches if b.batch_id == proposal.batch_id and b.facility_id == proposal.from_facility_id),
        None,
    )
    if source is None or source.quantity < proposal.quantity:
        raise InvalidActionError(f"Insufficient stock in batch {proposal.batch_id} to execute {proposal.id}.")
    source.quantity -= proposal.quantity

    dest_id = received_batch_id(proposal)
    destination = next((b for b in batches if b.batch_id == dest_id), None)
    if destination is not None:
        destination.quantity += proposal.quantity
        return
    batches.append(
        Batch(
            batch_id=dest_id,
            facility_id=proposal.to_facility_id,
            medicine_id=proposal.medicine_id,
            quantity=proposal.quantity,
            days_until_expiry=max(1, round(source.days_until_expiry - proposal.transit_days)),
        )
    )
