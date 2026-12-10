"""Scenario catalogue: simulated facilities, routes, medicines, batches and consumption history.

Scenario data lives in ``app/data/*.json`` (data, not code) and is validated with the
Pydantic domain models when loaded. Two scenarios ship with the platform:

* ``regional_network`` - 6 facilities x 8 WHO essential medicines with cold-chain
  constraints, demand surges and staggered expiry;
* ``example_3x3`` - the exact Facility A/B/C x Medicine X/Y/Z table from the problem
  statement (Facility A runs out of Medicine X in about 4 days while Facility B holds
  surplus that will partly expire).

Add a scenario by dropping a new JSON file with the same shape into ``app/data``.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict

from app.models import Batch, ConsumptionHistory, Facility, Medicine, PresetInfo, Route

DEFAULT_PRESET_ID = "regional_network"
DATA_DIR = Path(__file__).resolve().parent / "data"


class ScenarioPreset(BaseModel):
    """Immutable scenario definition. Batches are copied before the engine mutates them."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    description: str
    facilities: list[Facility]
    routes: list[Route]
    medicines: list[Medicine]
    batches: list[Batch]
    histories: list[ConsumptionHistory]


def load_preset(path: Path) -> ScenarioPreset:
    """Parse and validate one scenario file."""
    return ScenarioPreset.model_validate_json(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def get_all_presets() -> Mapping[str, ScenarioPreset]:
    """Load every scenario once; the default scenario is listed first."""
    presets = sorted(
        (load_preset(path) for path in DATA_DIR.glob("*.json")),
        key=lambda p: (p.id != DEFAULT_PRESET_ID, p.id),
    )
    return MappingProxyType({p.id: p for p in presets})


def list_preset_info() -> list[PresetInfo]:
    """Lightweight preset catalogue for the UI selector."""
    return [PresetInfo(id=p.id, name=p.name, description=p.description) for p in get_all_presets().values()]
