"""CSV export of the action plan (transfer orders + purchase orders) for authorised staff."""

from __future__ import annotations

import csv
import io

from app.models import NetworkAnalysisResponse

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
HEADER = (
    "type",
    "id",
    "status",
    "urgency",
    "medicine",
    "from_facility",
    "to_facility",
    "batch",
    "quantity",
    "estimated_cost_usd",
    "rationale",
)


def safe_cell(value: object) -> str:
    """Neutralise spreadsheet formula injection (CWE-1236) in exported cells."""
    text = str(value)
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


def build_plan_csv(analysis: NetworkAnalysisResponse) -> str:
    """Render all non-rejected transfers and purchase orders as CSV text."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    for p in analysis.transfer_proposals:
        if p.status == "rejected":
            continue
        writer.writerow(
            safe_cell(v)
            for v in (
                "transfer",
                p.id,
                p.status,
                "",
                p.medicine_name,
                p.from_facility_name,
                p.to_facility_name,
                p.batch_id,
                p.quantity,
                "",
                p.explanation.why_summary,
            )
        )
    for po in analysis.procurement_recommendations:
        if po.status == "rejected":
            continue
        writer.writerow(
            safe_cell(v)
            for v in (
                "purchase_order",
                po.id,
                po.status,
                po.urgency,
                po.medicine_name,
                "supplier",
                po.facility_name,
                "",
                po.recommended_order_qty,
                f"{po.estimated_cost:.2f}",
                po.explanation.why_summary,
            )
        )
    return buffer.getvalue()
