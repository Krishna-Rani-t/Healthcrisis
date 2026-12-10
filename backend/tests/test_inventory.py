"""Simulated dispatch of executed transfers (pure inventory movement)."""

from __future__ import annotations

import pytest

from app.engine.common import InvalidActionError
from app.engine.inventory import dispatch_transfer, received_batch_id
from app.engine.pipeline import SupplyIntelligenceEngine
from app.models import Batch, SimulationParams, TransferProposal


@pytest.fixture
def proposal() -> TransferProposal:
    analysis = SupplyIntelligenceEngine().run_analysis(SimulationParams(preset_id="example_3x3"))
    return next(t for t in analysis.transfer_proposals if (t.from_facility_id, t.to_facility_id) == ("fac-b", "fac-a"))


def _source(proposal: TransferProposal, quantity: int, expiry: int = 18) -> Batch:
    return Batch(
        batch_id=proposal.batch_id,
        facility_id=proposal.from_facility_id,
        medicine_id=proposal.medicine_id,
        quantity=quantity,
        days_until_expiry=expiry,
    )


def test_dispatch_moves_units_and_keeps_remaining_shelf_life(proposal: TransferProposal) -> None:
    batches = [_source(proposal, 60)]
    dispatch_transfer(batches, proposal)
    source, received = batches
    assert source.quantity == 60 - proposal.quantity
    assert received.batch_id == received_batch_id(proposal) == f"{proposal.batch_id}@{proposal.to_facility_id}"
    assert received.facility_id == proposal.to_facility_id
    assert received.quantity == proposal.quantity
    assert received.days_until_expiry == round(18 - proposal.transit_days)


def test_repeated_dispatch_merges_into_one_received_batch(proposal: TransferProposal) -> None:
    batches = [_source(proposal, 60)]
    dispatch_transfer(batches, proposal)
    dispatch_transfer(batches, proposal.model_copy(update={"quantity": 2}))
    received = [b for b in batches if b.batch_id == received_batch_id(proposal)]
    assert len(received) == 1
    assert received[0].quantity == proposal.quantity + 2


@pytest.mark.parametrize("available", [0, 1])
def test_dispatch_refuses_when_stock_is_short(proposal: TransferProposal, available: int) -> None:
    with pytest.raises(InvalidActionError, match="Insufficient stock"):
        dispatch_transfer([_source(proposal, available)], proposal)


def test_dispatch_refuses_when_source_batch_is_missing(proposal: TransferProposal) -> None:
    with pytest.raises(InvalidActionError):
        dispatch_transfer([], proposal)
