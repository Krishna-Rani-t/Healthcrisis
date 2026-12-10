"""Small builders for engine domain objects used across tests."""

from __future__ import annotations

from typing import Any

from app.models import DecisionExplanation, Facility, Medicine, StockForecast


def make_facility(fid: str, *, cold: bool = True, lead: int = 5, kind: str = "Central Hospital") -> Facility:
    return Facility(
        id=fid, name=fid.upper(), facility_type=kind, region="R", x=10, y=10, has_cold_chain=cold, lead_time_days=lead
    )


def make_medicine(mid: str = "m1", *, cold: bool = False, criticality: str = "high", **kwargs: Any) -> Medicine:
    return Medicine(
        id=mid, name=mid.title(), category="Test", cold_chain_required=cold, criticality=criticality, **kwargs
    )


def make_forecast(
    fac: str = "f1", med: str = "m1", *, demand: float = 2.0, on_hand: int = 50, **kw: Any
) -> StockForecast:
    data: dict[str, Any] = {
        "facility_id": fac,
        "facility_name": fac.upper(),
        "medicine_id": med,
        "medicine_name": med.title(),
        "on_hand_units": on_hand,
        "expiring_soon_units": 0,
        "avg_daily_demand": demand,
        "forecast_daily_demand": demand,
        "demand_std": 0.0,
        "trend_pct": 0.0,
        "surge_detected": False,
        "days_of_stock": round(on_hand / demand, 1),
        "lead_time_days": 5,
        "safety_stock_units": 10,
        "reorder_point_units": 20,
        "risk_level": "healthy",
        "predicted_stockout_day": None,
        "historical_series": [demand] * 14,
        "projected_series": [float(on_hand)] * 14,
        "explanation": DecisionExplanation(
            headline="h",
            why_summary="w",
            causal_factors=["c"],
            recommended_action="a",
            expected_impact="i",
            confidence_score=0.9,
        ),
    }
    data.update(kw)
    return StockForecast(**data)
