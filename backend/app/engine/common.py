"""Shared constants, errors and small helpers used across the engine."""

from __future__ import annotations

import hashlib
from typing import Final

# Service-level z-score (95 % cycle service level) used for variability buffers.
SERVICE_LEVEL_Z: Final = 1.65
# Weighting that lets life-critical medicines jump the redistribution queue.
CRITICALITY_WEIGHT: Final[dict[str, float]] = {"critical": 1.6, "high": 1.25, "standard": 1.0}
# Forecast horizon (days) averaged to obtain the planning demand rate.
FORECAST_HORIZON_DAYS: Final = 7
# Length of the projected depletion curve shown in the UI.
PROJECTION_DAYS: Final = 14
# Batches expiring within this many days with surplus are "immediate" risks.
IMMEDIATE_EXPIRY_DAYS: Final = 10
# Minimum units worth dispatching in a single transfer.
MIN_TRANSFER_UNITS: Final = 2
# Procurement review cycle (days) added on top of lead time + safety stock.
REVIEW_CYCLE_DAYS: Final = 7
# Purchase orders are rounded up to pack multiples of this size.
PACK_SIZE: Final = 5
MIN_ORDER_UNITS: Final = 10
# Floor for any demand rate so days-of-stock never divides by zero.
MIN_DAILY_DEMAND: Final = 0.1
# Bounded audit trail (keeps memory constant under long-running sessions).
ACTION_LOG_LIMIT: Final = 100

PairKey = tuple[str, str]


class EngineError(Exception):
    """Base class for domain errors raised by the engine."""


class UnknownEntityError(EngineError, KeyError):
    """A referenced preset, proposal or purchase order does not exist."""

    def __str__(self) -> str:  # KeyError would otherwise wrap the message in quotes
        return str(self.args[0]) if self.args else "Unknown entity"


class InvalidActionError(EngineError, ValueError):
    """The requested action is not allowed in the current state."""


def stable_id(prefix: str, *parts: str) -> str:
    """Deterministic short identifier derived from the entity's natural key.

    IDs stay identical across re-runs of the analysis, so a human approval
    always stays attached to the same transfer / purchase order even when
    the list is re-sorted by a new what-if scenario.
    """
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:8].upper()
    return f"{prefix}-{digest}"


def plural(count: int, noun: str) -> str:
    """``plural(1, "unit") -> "1 unit"``, ``plural(3, "unit") -> "3 units"``."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def clamp(value: float, low: float, high: float) -> float:
    """Clamp ``value`` into the closed interval [low, high]."""
    return max(low, min(high, value))


def safe_days_of_stock(units: float, daily_demand: float) -> float:
    """Days of stock rounded to 0.1, guarding against zero demand."""
    return round(units / max(daily_demand, MIN_DAILY_DEMAND), 1)
