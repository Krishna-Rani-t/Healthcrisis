"""HTTP API contract tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def test_health_reports_version_and_backends(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body == {"status": "ok", "version": "2.0.0", "copilot_backend": "rules", "approval_auth_required": False}


def test_presets_listing(client: TestClient) -> None:
    ids = {p["id"] for p in client.get("/api/presets").json()}
    assert ids == {"regional_network", "example_3x3"}


def test_analysis_roundtrip_with_simulation(client: TestClient) -> None:
    assert client.get("/api/analysis").status_code == 200
    res = client.post("/api/analysis", json={"preset_id": "regional_network", "demand_surge_multiplier": 1.3})
    assert res.status_code == 200
    data = res.json()
    assert data["kpis"]["critical_stockout_risks"] >= 1
    assert data["transfer_proposals"] and data["procurement_recommendations"]
    assert data["simulation_params"]["demand_surge_multiplier"] == 1.3


@pytest.mark.parametrize(
    "payload",
    [
        {"preset_id": "../../etc/passwd"},
        {"demand_surge_multiplier": 99},
        {"safety_days": 0},
        {"disrupted_routes": ["not a route"]},
        {"disrupted_routes": ["a->b"] * 51},
        {"surge_facility_id": "<script>"},
        {"unexpected_field": True},
    ],
)
def test_invalid_simulation_params_are_rejected(client: TestClient, payload: dict[str, object]) -> None:
    res = client.post("/api/analysis", json=payload)
    assert res.status_code == 422
    assert "<script>" not in res.text  # never reflect hostile input back


def test_unknown_entities_map_to_http_errors(client: TestClient) -> None:
    assert client.post("/api/analysis", json={"preset_id": "unknown"}).status_code == 404
    assert client.post("/api/analysis", json={"surge_facility_id": "ghost"}).status_code == 400
    assert client.post("/api/reset?preset_id=unknown").status_code == 404
    assert client.post("/api/reset?preset_id=BAD!").status_code == 422


def test_transfer_workflow_over_http(client: TestClient) -> None:
    data = client.post("/api/reset?preset_id=example_3x3").json()
    transfer_id = data["transfer_proposals"][0]["id"]

    approved = client.post(f"/api/transfers/{transfer_id}/action", json={"action": "approve"}).json()
    assert next(t for t in approved["transfer_proposals"] if t["id"] == transfer_id)["status"] == "approved"

    bad_qty = client.post(f"/api/transfers/{transfer_id}/action", json={"action": "update_qty", "quantity": 99999})
    assert bad_qty.status_code == 400
    missing_qty = client.post(f"/api/transfers/{transfer_id}/action", json={"action": "update_qty"})
    assert missing_qty.status_code == 422

    executed = client.post(f"/api/transfers/{transfer_id}/action", json={"action": "execute"})
    assert executed.status_code == 200
    assert executed.json()["transfer_action_log"][0].count("Executed") == 1


@pytest.mark.parametrize("bad_id", ["TRF-xyz", "TRF-0000000G", "../../etc", "PO-12345678"])
def test_transfer_ids_are_pattern_validated(client: TestClient, bad_id: str) -> None:
    res = client.post(f"/api/transfers/{bad_id}/action", json={"action": "approve"})
    assert res.status_code in (404, 422)


def test_procurement_workflow_over_http(client: TestClient) -> None:
    data = client.get("/api/analysis").json()
    po_id = data["procurement_recommendations"][0]["id"]
    res = client.post(f"/api/procurement/{po_id}/action", json={"action": "approve"})
    assert res.status_code == 200
    assert next(p for p in res.json()["procurement_recommendations"] if p["id"] == po_id)["status"] == "approved"
    assert client.post("/api/procurement/PO-00000000/action", json={"action": "approve"}).status_code == 404
    assert client.post(f"/api/procurement/{po_id}/action", json={"action": "delete"}).status_code == 422


def test_copilot_answers_from_data(client: TestClient) -> None:
    client.post("/api/reset?preset_id=example_3x3")
    res = client.post("/api/copilot", json={"question": "Why will Facility A run out of Medicine X?"})
    assert res.status_code == 200
    body = res.json()
    assert body["source"] == "rules"
    assert "Facility A" in body["answer"]
    assert body["grounded_on"] == ["fac-a:med-x"]


@pytest.mark.parametrize("question", ["", "hi", "x" * 501])
def test_copilot_question_length_is_bounded(client: TestClient, question: str) -> None:
    assert client.post("/api/copilot", json={"question": question}).status_code == 422


def test_plan_export_is_csv_attachment(client: TestClient) -> None:
    res = client.get("/api/export/plan.csv")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert "attachment" in res.headers["content-disposition"]
    assert res.text.splitlines()[0].startswith("type,id,status")


def test_unknown_api_route_is_404(client: TestClient) -> None:
    assert client.get("/api/does-not-exist").status_code == 404


def test_spa_is_served_with_safe_fallback(make_client, tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>MedSupply</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (dist / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("top secret")
    client = make_client(frontend_dist=dist)

    index = client.get("/")
    assert index.status_code == 200 and "MedSupply" in index.text
    assert index.headers["cache-control"] == "no-cache"
    assert client.get("/some/client/route").text == index.text
    assert client.head("/").status_code == 200
    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert "immutable" in asset.headers["cache-control"]
    assert client.get("/favicon.svg").text == "<svg/>"
    assert "top secret" not in client.get("/..%2Fsecret.txt").text
    assert client.get("/api/nothing").status_code == 404
