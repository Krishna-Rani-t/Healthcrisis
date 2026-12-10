"""Simulated scenario data: facilities, routes, medicines, batches and consumption history.

Two presets ship with the platform:

* ``regional_network`` - a 6-facility, 8-medicine regional network with cold-chain
  constraints, demand surges and staggered expiry.
* ``example_3x3`` - the exact Facility A/B/C x Medicine X/Y/Z table from the
  problem statement (Facility A runs out of Medicine X in ~4 days while
  Facility B holds surplus that will partly expire).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType

from app.models import Batch, ConsumptionHistory, Facility, Medicine, PresetInfo, Route

DEFAULT_PRESET_ID = "regional_network"


@dataclass(frozen=True)
class ScenarioPreset:
    """Immutable scenario definition. Batches are deep-copied before mutation."""

    id: str
    name: str
    description: str
    facilities: list[Facility]
    routes: list[Route]
    medicines: list[Medicine]
    batches: list[Batch]
    histories: list[ConsumptionHistory]


def build_example_3x3_preset() -> ScenarioPreset:
    """
    Reproduces the exact 3-facility, 3-medicine scenario:
      Medicine X: Facility A = 5, Facility B = 100, Facility C = 20
      Medicine Y: Facility A = 80, Facility B = 10, Facility C = 15
      Medicine Z: Facility A = 20, Facility B = 15, Facility C = 120
    """
    facilities = [
        Facility(
            id="fac-a",
            name="Facility A (Metro General)",
            facility_type="District Hospital",
            region="North Sector",
            x=22.0,
            y=30.0,
            has_cold_chain=True,
            lead_time_days=7,
        ),
        Facility(
            id="fac-b",
            name="Facility B (Central Depot)",
            facility_type="Central Hospital",
            region="Central Sector",
            x=76.0,
            y=28.0,
            has_cold_chain=True,
            lead_time_days=6,
        ),
        Facility(
            id="fac-c",
            name="Facility C (South Clinic)",
            facility_type="Rural Clinic",
            region="South Sector",
            x=50.0,
            y=78.0,
            has_cold_chain=True,
            lead_time_days=8,
        ),
    ]

    routes = [
        Route(
            from_facility_id="fac-a",
            to_facility_id="fac-b",
            distance_km=42.0,
            transit_days=0.5,
            cold_chain_capable=True,
        ),
        Route(
            from_facility_id="fac-b",
            to_facility_id="fac-c",
            distance_km=58.0,
            transit_days=0.75,
            cold_chain_capable=True,
        ),
        Route(
            from_facility_id="fac-a",
            to_facility_id="fac-c",
            distance_km=68.0,
            transit_days=1.0,
            cold_chain_capable=True,
        ),
    ]

    medicines = [
        Medicine(
            id="med-x",
            name="Medicine X (Ceftriaxone IV)",
            category="Essential Antibiotic",
            unit="units",
            cold_chain_required=False,
            criticality="critical",
            unit_cost=18.0,
            min_usable_shelf_life_days=5,
        ),
        Medicine(
            id="med-y",
            name="Medicine Y (Insulin Vial)",
            category="Endocrine / Cold-Chain",
            unit="units",
            cold_chain_required=True,
            criticality="critical",
            unit_cost=26.0,
            min_usable_shelf_life_days=5,
        ),
        Medicine(
            id="med-z",
            name="Medicine Z (Artemether Pack)",
            category="Antimalarial / Acute",
            unit="units",
            cold_chain_required=False,
            criticality="high",
            unit_cost=14.0,
            min_usable_shelf_life_days=5,
        ),
    ]

    # Exact totals:
    # Med X: A=5, B=100, C=20
    # Med Y: A=80, B=10, C=15
    # Med Z: A=20, B=15, C=120
    batches = [
        # Medicine X
        Batch(batch_id="BX-A01", facility_id="fac-a", medicine_id="med-x", quantity=5, days_until_expiry=38),
        Batch(batch_id="BX-B01", facility_id="fac-b", medicine_id="med-x", quantity=60, days_until_expiry=18),
        Batch(batch_id="BX-B02", facility_id="fac-b", medicine_id="med-x", quantity=40, days_until_expiry=55),
        Batch(batch_id="BX-C01", facility_id="fac-c", medicine_id="med-x", quantity=20, days_until_expiry=42),
        # Medicine Y
        Batch(batch_id="BY-A01", facility_id="fac-a", medicine_id="med-y", quantity=50, days_until_expiry=19),
        Batch(batch_id="BY-A02", facility_id="fac-a", medicine_id="med-y", quantity=30, days_until_expiry=62),
        Batch(batch_id="BY-B01", facility_id="fac-b", medicine_id="med-y", quantity=10, days_until_expiry=35),
        Batch(batch_id="BY-C01", facility_id="fac-c", medicine_id="med-y", quantity=15, days_until_expiry=40),
        # Medicine Z
        Batch(batch_id="BZ-A01", facility_id="fac-a", medicine_id="med-z", quantity=20, days_until_expiry=36),
        Batch(batch_id="BZ-B01", facility_id="fac-b", medicine_id="med-z", quantity=15, days_until_expiry=33),
        Batch(batch_id="BZ-C01", facility_id="fac-c", medicine_id="med-z", quantity=75, days_until_expiry=21),
        Batch(batch_id="BZ-C02", facility_id="fac-c", medicine_id="med-z", quantity=45, days_until_expiry=68),
    ]

    histories = [
        # Facility A Med X: ~1.25/day -> 5 units = 4.0 days of stock!
        ConsumptionHistory(
            facility_id="fac-a",
            medicine_id="med-x",
            daily_usage=[1.0, 1.0, 1.2, 1.1, 1.2, 1.3, 1.2, 1.3, 1.2, 1.3, 1.3, 1.4, 1.3, 1.3],
        ),
        # Facility B Med X: ~2.0/day -> 60 units expiring in 18d => 24 units expire unused
        ConsumptionHistory(
            facility_id="fac-b",
            medicine_id="med-x",
            daily_usage=[2.0, 1.9, 2.1, 2.0, 2.0, 1.8, 2.1, 2.0, 2.0, 2.1, 1.9, 2.0, 2.0, 2.0],
        ),
        # Facility C Med X: ~2.0/day -> 10 days of stock
        ConsumptionHistory(
            facility_id="fac-c",
            medicine_id="med-x",
            daily_usage=[2.0, 2.1, 1.9, 2.0, 2.0, 2.2, 1.8, 2.0, 2.1, 1.9, 2.0, 2.0, 2.1, 1.9],
        ),
        # Medicine Y
        ConsumptionHistory(
            facility_id="fac-a",
            medicine_id="med-y",
            daily_usage=[1.5, 1.4, 1.6, 1.5, 1.5, 1.4, 1.6, 1.5, 1.5, 1.5, 1.4, 1.6, 1.5, 1.5],
        ),
        ConsumptionHistory(
            facility_id="fac-b",
            medicine_id="med-y",
            daily_usage=[2.1, 2.2, 2.3, 2.4, 2.3, 2.4, 2.5, 2.6, 2.5, 2.6, 2.7, 2.6, 2.7, 2.8],
        ),
        ConsumptionHistory(
            facility_id="fac-c",
            medicine_id="med-y",
            daily_usage=[2.0, 2.1, 2.0, 1.9, 2.0, 2.1, 2.0, 2.0, 2.1, 2.0, 2.0, 2.1, 2.0, 2.0],
        ),
        # Medicine Z
        ConsumptionHistory(
            facility_id="fac-a",
            medicine_id="med-z",
            daily_usage=[3.2, 3.3, 3.4, 3.5, 3.4, 3.5, 3.6, 3.5, 3.6, 3.5, 3.6, 3.7, 3.6, 3.6],
        ),
        ConsumptionHistory(
            facility_id="fac-b",
            medicine_id="med-z",
            daily_usage=[3.4, 3.5, 3.6, 3.6, 3.7, 3.8, 3.7, 3.8, 3.9, 3.8, 3.9, 4.0, 3.9, 4.0],
        ),
        ConsumptionHistory(
            facility_id="fac-c",
            medicine_id="med-z",
            daily_usage=[2.0, 2.1, 1.9, 2.0, 2.0, 1.9, 2.1, 2.0, 2.0, 2.0, 1.9, 2.1, 2.0, 2.0],
        ),
    ]

    return ScenarioPreset(
        id="example_3x3",
        name="Classic 3-Facility Scenario (A / B / C)",
        description=(
            "Reference scenario with Facilities A, B, C and Medicines X, Y, Z demonstrating "
            "a 4-day stockout risk and expiring-surplus matching."
        ),
        facilities=facilities,
        routes=routes,
        medicines=medicines,
        batches=batches,
        histories=histories,
    )


def build_regional_network_preset() -> ScenarioPreset:
    """
    Realistic 6-facility regional healthcare supply network with 8 WHO essential medicines,
    cold-chain constraints, demand surges, and expiring batches.
    """
    facilities = [
        Facility(
            id="central-hub",
            name="St. Jude Central Medical Hub",
            facility_type="Central Hospital",
            region="Metro Core",
            x=48.0,
            y=44.0,
            has_cold_chain=True,
            lead_time_days=5,
        ),
        Facility(
            id="west-cold",
            name="West Plains Cold-Chain Depot",
            facility_type="Cold-Chain Hub",
            region="West Corridor",
            x=18.0,
            y=38.0,
            has_cold_chain=True,
            lead_time_days=4,
        ),
        Facility(
            id="north-dist",
            name="North Valley District Hospital",
            facility_type="District Hospital",
            region="Northern Valley",
            x=44.0,
            y=14.0,
            has_cold_chain=True,
            lead_time_days=7,
        ),
        Facility(
            id="east-clinic",
            name="East River Rural Clinic",
            facility_type="Rural Clinic",
            region="Eastern Basin",
            x=82.0,
            y=32.0,
            has_cold_chain=False,
            lead_time_days=9,
        ),
        Facility(
            id="south-clinic",
            name="South Ridge Community Clinic",
            facility_type="Rural Clinic",
            region="Southern Foothills",
            x=62.0,
            y=80.0,
            has_cold_chain=True,
            lead_time_days=9,
        ),
        Facility(
            id="highland-post",
            name="Highland Outreach Clinic",
            facility_type="Rural Clinic",
            region="Highland Ridge",
            x=22.0,
            y=78.0,
            has_cold_chain=True,
            lead_time_days=10,
        ),
    ]

    routes = [
        Route(
            from_facility_id="central-hub",
            to_facility_id="west-cold",
            distance_km=46.0,
            transit_days=0.4,
            cold_chain_capable=True,
        ),
        Route(
            from_facility_id="central-hub",
            to_facility_id="north-dist",
            distance_km=52.0,
            transit_days=0.5,
            cold_chain_capable=True,
        ),
        Route(
            from_facility_id="central-hub",
            to_facility_id="east-clinic",
            distance_km=74.0,
            transit_days=0.9,
            cold_chain_capable=False,
        ),
        Route(
            from_facility_id="central-hub",
            to_facility_id="south-clinic",
            distance_km=64.0,
            transit_days=0.8,
            cold_chain_capable=True,
        ),
        Route(
            from_facility_id="central-hub",
            to_facility_id="highland-post",
            distance_km=82.0,
            transit_days=1.1,
            cold_chain_capable=True,
        ),
        Route(
            from_facility_id="west-cold",
            to_facility_id="north-dist",
            distance_km=68.0,
            transit_days=0.7,
            cold_chain_capable=True,
        ),
        Route(
            from_facility_id="west-cold",
            to_facility_id="highland-post",
            distance_km=55.0,
            transit_days=0.7,
            cold_chain_capable=True,
        ),
        Route(
            from_facility_id="north-dist",
            to_facility_id="east-clinic",
            distance_km=66.0,
            transit_days=0.8,
            cold_chain_capable=False,
        ),
        Route(
            from_facility_id="south-clinic",
            to_facility_id="east-clinic",
            distance_km=78.0,
            transit_days=1.0,
            cold_chain_capable=False,
        ),
        Route(
            from_facility_id="south-clinic",
            to_facility_id="highland-post",
            distance_km=60.0,
            transit_days=0.8,
            cold_chain_capable=True,
        ),
    ]

    medicines = [
        Medicine(
            id="insulin",
            name="Insulin Glargine 100U",
            category="Cold-Chain / Endocrine",
            unit="vials",
            cold_chain_required=True,
            criticality="critical",
            unit_cost=28.0,
            min_usable_shelf_life_days=5,
        ),
        Medicine(
            id="oxytocin",
            name="Oxytocin 10 IU/mL",
            category="Maternal Health / Cold-Chain",
            unit="ampoules",
            cold_chain_required=True,
            criticality="critical",
            unit_cost=9.5,
            min_usable_shelf_life_days=5,
        ),
        Medicine(
            id="ceftriaxone",
            name="Ceftriaxone 1g IV",
            category="Essential Antibiotic",
            unit="vials",
            cold_chain_required=False,
            criticality="critical",
            unit_cost=12.0,
            min_usable_shelf_life_days=5,
        ),
        Medicine(
            id="artemether",
            name="Artemether-Lumefantrine",
            category="Antimalarial",
            unit="packs",
            cold_chain_required=False,
            criticality="critical",
            unit_cost=7.5,
            min_usable_shelf_life_days=5,
        ),
        Medicine(
            id="epinephrine",
            name="Epinephrine 1mg/mL",
            category="Emergency / Anaphylaxis",
            unit="ampoules",
            cold_chain_required=False,
            criticality="critical",
            unit_cost=15.0,
            min_usable_shelf_life_days=5,
        ),
        Medicine(
            id="amoxicillin",
            name="Amoxicillin 500mg",
            category="Primary Care Antibiotic",
            unit="blisters",
            cold_chain_required=False,
            criticality="high",
            unit_cost=4.2,
            min_usable_shelf_life_days=6,
        ),
        Medicine(
            id="ors",
            name="Oral Rehydration Salts",
            category="Pediatric / Hydration",
            unit="sachets",
            cold_chain_required=False,
            criticality="high",
            unit_cost=1.4,
            min_usable_shelf_life_days=7,
        ),
        Medicine(
            id="metformin",
            name="Metformin 500mg",
            category="Chronic Care",
            unit="packs",
            cold_chain_required=False,
            criticality="standard",
            unit_cost=3.8,
            min_usable_shelf_life_days=7,
        ),
    ]

    # Carefully structured stock profiles (quantities + expiry windows + histories)
    inventory_spec: dict[tuple[str, str], tuple[list[tuple[int, int]], list[float]]] = {
        # (facility, medicine): ([(qty, days_until_expiry), ...], 14-day consumption)
        ("central-hub", "insulin"): (
            [(45, 22), (80, 65)],
            [4.2, 4.0, 4.1, 4.3, 4.2, 4.0, 4.1, 4.4, 4.2, 4.3, 4.1, 4.2, 4.3, 4.2],
        ),
        ("west-cold", "insulin"): (
            [(110, 17), (95, 72)],
            [2.4, 2.5, 2.3, 2.4, 2.5, 2.4, 2.3, 2.4, 2.5, 2.4, 2.3, 2.4, 2.5, 2.4],
        ),
        ("north-dist", "insulin"): ([(14, 34)], [3.2, 3.4, 3.5, 3.6, 3.5, 3.8, 3.9, 4.0, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6]),
        ("east-clinic", "insulin"): ([(0, 30)], [0.1] * 14),  # Non-cold-chain clinic does not stock insulin
        ("south-clinic", "insulin"): (
            [(9, 29)],
            [2.2, 2.3, 2.4, 2.4, 2.5, 2.5, 2.6, 2.7, 2.7, 2.8, 2.8, 2.9, 2.9, 3.0],
        ),
        ("highland-post", "insulin"): (
            [(7, 38)],
            [1.6, 1.6, 1.7, 1.7, 1.8, 1.8, 1.9, 1.9, 2.0, 2.0, 2.0, 2.1, 2.1, 2.2],
        ),
        ("central-hub", "oxytocin"): (
            [(70, 25), (90, 70)],
            [4.5, 4.6, 4.4, 4.5, 4.7, 4.6, 4.5, 4.4, 4.6, 4.5, 4.7, 4.5, 4.6, 4.5],
        ),
        ("west-cold", "oxytocin"): (
            [(130, 16), (60, 60)],
            [2.1, 2.0, 2.2, 2.1, 2.0, 2.1, 2.2, 2.0, 2.1, 2.1, 2.0, 2.1, 2.2, 2.1],
        ),
        ("north-dist", "oxytocin"): (
            [(42, 40)],
            [3.1, 3.2, 3.0, 3.1, 3.2, 3.1, 3.0, 3.2, 3.1, 3.1, 3.2, 3.0, 3.1, 3.1],
        ),
        ("east-clinic", "oxytocin"): ([(0, 30)], [0.1] * 14),
        ("south-clinic", "oxytocin"): (
            [(12, 33)],
            [2.5, 2.6, 2.7, 2.8, 2.8, 2.9, 3.0, 3.1, 3.2, 3.2, 3.3, 3.4, 3.5, 3.5],
        ),
        ("highland-post", "oxytocin"): (
            [(6, 41)],
            [1.5, 1.6, 1.6, 1.7, 1.7, 1.8, 1.8, 1.9, 1.9, 2.0, 2.0, 2.1, 2.1, 2.2],
        ),
        ("central-hub", "ceftriaxone"): (
            [(95, 20), (140, 80)],
            [6.0, 6.2, 5.9, 6.1, 6.0, 6.3, 6.1, 6.0, 6.2, 6.1, 6.0, 6.2, 6.1, 6.0],
        ),
        ("west-cold", "ceftriaxone"): (
            [(65, 45)],
            [3.0, 3.1, 2.9, 3.0, 3.1, 3.0, 2.9, 3.0, 3.1, 3.0, 3.0, 3.1, 2.9, 3.0],
        ),
        ("north-dist", "ceftriaxone"): (
            [(18, 36)],
            [4.1, 4.3, 4.4, 4.6, 4.7, 4.9, 5.0, 5.2, 5.3, 5.5, 5.6, 5.8, 5.9, 6.0],
        ),
        ("east-clinic", "ceftriaxone"): (
            [(11, 28)],
            [2.8, 2.9, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 4.0, 4.1],
        ),
        ("south-clinic", "ceftriaxone"): (
            [(85, 18), (40, 55)],
            [2.2, 2.1, 2.3, 2.2, 2.1, 2.2, 2.3, 2.1, 2.2, 2.2, 2.1, 2.3, 2.2, 2.1],
        ),
        ("highland-post", "ceftriaxone"): (
            [(28, 50)],
            [2.0, 2.1, 2.0, 1.9, 2.0, 2.1, 2.0, 2.0, 2.1, 2.0, 2.0, 2.1, 2.0, 2.0],
        ),
        ("central-hub", "artemether"): (
            [(160, 21), (120, 75)],
            [5.0, 5.2, 5.1, 4.9, 5.0, 5.1, 5.2, 5.0, 5.1, 5.0, 4.9, 5.1, 5.2, 5.0],
        ),
        ("west-cold", "artemether"): (
            [(55, 48)],
            [2.5, 2.4, 2.6, 2.5, 2.5, 2.4, 2.6, 2.5, 2.5, 2.6, 2.4, 2.5, 2.5, 2.6],
        ),
        ("north-dist", "artemether"): (
            [(60, 52)],
            [3.2, 3.1, 3.3, 3.2, 3.0, 3.2, 3.3, 3.1, 3.2, 3.2, 3.1, 3.3, 3.2, 3.2],
        ),
        ("east-clinic", "artemether"): (
            [(15, 31)],
            [4.0, 4.2, 4.4, 4.6, 4.8, 5.0, 5.2, 5.4, 5.6, 5.8, 6.0, 6.2, 6.4, 6.5],
        ),
        ("south-clinic", "artemether"): (
            [(48, 44)],
            [2.8, 2.7, 2.9, 2.8, 2.8, 2.9, 2.7, 2.8, 2.8, 2.9, 2.8, 2.7, 2.8, 2.9],
        ),
        ("highland-post", "artemether"): (
            [(9, 26)],
            [2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7],
        ),
        ("central-hub", "epinephrine"): (
            [(68, 42)],
            [3.0, 3.1, 2.9, 3.0, 3.0, 3.1, 2.9, 3.0, 3.1, 3.0, 3.0, 3.1, 2.9, 3.0],
        ),
        ("west-cold", "epinephrine"): (
            [(92, 19), (50, 65)],
            [1.6, 1.5, 1.7, 1.6, 1.5, 1.6, 1.7, 1.6, 1.5, 1.6, 1.6, 1.7, 1.5, 1.6],
        ),
        ("north-dist", "epinephrine"): (
            [(8, 30)],
            [2.0, 2.1, 2.2, 2.2, 2.3, 2.4, 2.4, 2.5, 2.6, 2.6, 2.7, 2.8, 2.8, 2.9],
        ),
        ("east-clinic", "epinephrine"): (
            [(24, 45)],
            [1.4, 1.5, 1.4, 1.5, 1.4, 1.5, 1.4, 1.5, 1.4, 1.5, 1.4, 1.5, 1.4, 1.5],
        ),
        ("south-clinic", "epinephrine"): (
            [(30, 50)],
            [1.6, 1.6, 1.7, 1.6, 1.5, 1.6, 1.7, 1.6, 1.6, 1.5, 1.6, 1.7, 1.6, 1.6],
        ),
        ("highland-post", "epinephrine"): (
            [(18, 39)],
            [1.1, 1.1, 1.2, 1.1, 1.2, 1.1, 1.2, 1.1, 1.2, 1.1, 1.2, 1.1, 1.2, 1.2],
        ),
        ("central-hub", "amoxicillin"): (
            [(220, 55)],
            [11.0, 11.2, 10.8, 11.1, 11.0, 11.3, 10.9, 11.0, 11.2, 11.1, 10.9, 11.0, 11.2, 11.0],
        ),
        ("west-cold", "amoxicillin"): (
            [(140, 24), (100, 70)],
            [4.2, 4.0, 4.3, 4.1, 4.2, 4.0, 4.1, 4.3, 4.2, 4.1, 4.0, 4.2, 4.1, 4.2],
        ),
        ("north-dist", "amoxicillin"): (
            [(130, 48)],
            [7.0, 7.1, 6.9, 7.0, 7.2, 7.0, 6.8, 7.1, 7.0, 7.2, 6.9, 7.0, 7.1, 7.0],
        ),
        ("east-clinic", "amoxicillin"): (
            [(22, 33)],
            [6.0, 6.2, 6.4, 6.6, 6.8, 7.0, 7.2, 7.4, 7.6, 7.8, 8.0, 8.2, 8.4, 8.5],
        ),
        ("south-clinic", "amoxicillin"): (
            [(95, 42)],
            [5.0, 5.1, 4.9, 5.0, 5.1, 5.0, 4.9, 5.1, 5.0, 5.0, 5.1, 4.9, 5.0, 5.1],
        ),
        ("highland-post", "amoxicillin"): (
            [(60, 44)],
            [3.4, 3.5, 3.4, 3.3, 3.5, 3.4, 3.5, 3.4, 3.5, 3.4, 3.3, 3.5, 3.4, 3.5],
        ),
        ("central-hub", "ors"): (
            [(340, 23), (220, 85)],
            [14.0, 13.8, 14.2, 14.0, 13.9, 14.1, 14.0, 14.2, 13.8, 14.0, 14.1, 13.9, 14.0, 14.1],
        ),
        ("west-cold", "ors"): ([(180, 60)], [6.0, 6.1, 5.9, 6.0, 6.2, 6.0, 5.9, 6.0, 6.1, 6.0, 5.9, 6.1, 6.0, 6.0]),
        ("north-dist", "ors"): ([(170, 52)], [8.5, 8.4, 8.6, 8.5, 8.7, 8.5, 8.4, 8.6, 8.5, 8.5, 8.6, 8.4, 8.5, 8.6]),
        ("east-clinic", "ors"): (
            [(42, 36)],
            [9.0, 9.5, 9.8, 10.2, 10.6, 11.0, 11.4, 11.8, 12.2, 12.6, 13.0, 13.4, 13.8, 14.0],
        ),
        ("south-clinic", "ors"): ([(125, 45)], [6.2, 6.3, 6.1, 6.2, 6.3, 6.2, 6.1, 6.3, 6.2, 6.2, 6.3, 6.1, 6.2, 6.2]),
        ("highland-post", "ors"): ([(25, 34)], [5.0, 5.2, 5.4, 5.6, 5.8, 6.0, 6.2, 6.4, 6.6, 6.8, 7.0, 7.2, 7.4, 7.5]),
        ("central-hub", "metformin"): (
            [(190, 62)],
            [8.0, 8.1, 7.9, 8.0, 8.2, 8.0, 7.9, 8.1, 8.0, 8.0, 8.1, 7.9, 8.0, 8.0],
        ),
        ("west-cold", "metformin"): (
            [(110, 58)],
            [4.0, 4.1, 3.9, 4.0, 4.0, 4.1, 3.9, 4.0, 4.1, 4.0, 4.0, 4.1, 3.9, 4.0],
        ),
        ("north-dist", "metformin"): (
            [(105, 50)],
            [5.5, 5.4, 5.6, 5.5, 5.5, 5.6, 5.4, 5.5, 5.5, 5.6, 5.4, 5.5, 5.5, 5.6],
        ),
        ("east-clinic", "metformin"): (
            [(75, 48)],
            [4.2, 4.3, 4.1, 4.2, 4.3, 4.2, 4.1, 4.2, 4.3, 4.2, 4.2, 4.3, 4.1, 4.2],
        ),
        ("south-clinic", "metformin"): (
            [(180, 22), (80, 75)],
            [3.2, 3.1, 3.3, 3.2, 3.2, 3.1, 3.3, 3.2, 3.2, 3.1, 3.3, 3.2, 3.2, 3.2],
        ),
        ("highland-post", "metformin"): (
            [(16, 35)],
            [3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 4.0, 4.1, 4.2, 4.3, 4.4],
        ),
    }

    batches: list[Batch] = []
    histories: list[ConsumptionHistory] = []
    batch_counter = 1
    fac_by_id = {f.id: f for f in facilities}
    med_by_id = {m.id: m for m in medicines}

    for (fac_id, med_id), (batch_tuples, usage) in inventory_spec.items():
        # Non-cold-chain facilities cannot legally store cold-chain medicines: skip them.
        fac = fac_by_id[fac_id]
        med = med_by_id[med_id]
        if med.cold_chain_required and not fac.has_cold_chain:
            continue

        for qty, exp in batch_tuples:
            if qty > 0:
                batches.append(
                    Batch(
                        batch_id=f"LOT-{batch_counter:03d}",
                        facility_id=fac_id,
                        medicine_id=med_id,
                        quantity=qty,
                        days_until_expiry=exp,
                    )
                )
                batch_counter += 1
        histories.append(ConsumptionHistory(facility_id=fac_id, medicine_id=med_id, daily_usage=usage))

    return ScenarioPreset(
        id="regional_network",
        name="Regional Health Network (6 Facilities, 8 Medicines)",
        description=(
            "Multi-tier regional supply chain with cold-chain depots, rural clinics, "
            "rising demand surges and staggered batch expiry risks."
        ),
        facilities=facilities,
        routes=routes,
        medicines=medicines,
        batches=batches,
        histories=histories,
    )


@lru_cache(maxsize=1)
def get_all_presets() -> Mapping[str, ScenarioPreset]:
    """Build every preset once and return a read-only mapping keyed by preset id."""
    presets = (build_regional_network_preset(), build_example_3x3_preset())
    return MappingProxyType({p.id: p for p in presets})


def list_preset_info() -> list[PresetInfo]:
    """Lightweight preset catalogue for the UI selector."""
    return [PresetInfo(id=p.id, name=p.name, description=p.description) for p in get_all_presets().values()]
