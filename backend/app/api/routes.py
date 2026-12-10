"""REST endpoints. Thin adapters: validation happens in models, logic in the engine."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app import __version__
from app.core.config import Settings
from app.core.security import require_approver
from app.engine.pipeline import SupplyIntelligenceEngine
from app.models import (
    ENTITY_ID_PATTERN,
    PROCUREMENT_ID_PATTERN,
    TRANSFER_ID_PATTERN,
    CopilotRequest,
    CopilotResponse,
    HealthResponse,
    NetworkAnalysisResponse,
    PresetInfo,
    ProcurementActionRequest,
    SimulationParams,
    TransferActionRequest,
)
from app.services.copilot import CopilotService
from app.services.export import build_plan_csv

router = APIRouter(prefix="/api")


def get_engine(request: Request) -> SupplyIntelligenceEngine:
    engine: SupplyIntelligenceEngine = request.app.state.engine
    return engine


def get_copilot(request: Request) -> CopilotService:
    copilot: CopilotService = request.app.state.copilot
    return copilot


EngineDep = Annotated[SupplyIntelligenceEngine, Depends(get_engine)]
CopilotDep = Annotated[CopilotService, Depends(get_copilot)]


@router.get("/health", response_model=HealthResponse, tags=["system"])
def health(request: Request, copilot: CopilotDep) -> HealthResponse:
    """Liveness probe used by Cloud Run and the UI."""
    settings: Settings = request.app.state.settings
    return HealthResponse(
        status="ok",
        version=__version__,
        copilot_backend="gemini" if copilot.backend == "gemini" else "rules",
        approval_auth_required=bool(settings.approver_api_key),
    )


@router.get("/presets", response_model=list[PresetInfo], tags=["scenarios"])
def list_presets(engine: EngineDep) -> list[PresetInfo]:
    return engine.list_presets()


@router.get("/analysis", response_model=NetworkAnalysisResponse, tags=["analysis"])
def get_analysis(engine: EngineDep) -> NetworkAnalysisResponse:
    """Latest analysis for the active scenario."""
    return engine.get_current_analysis()


@router.post("/analysis", response_model=NetworkAnalysisResponse, tags=["analysis"])
def run_analysis(params: SimulationParams, engine: EngineDep) -> NetworkAnalysisResponse:
    """Re-run the full pipeline with what-if simulation parameters."""
    return engine.run_analysis(params)


@router.post("/reset", response_model=NetworkAnalysisResponse, tags=["scenarios"])
def reset_scenario(
    engine: EngineDep,
    preset_id: Annotated[str | None, Query(pattern=ENTITY_ID_PATTERN, max_length=64)] = None,
) -> NetworkAnalysisResponse:
    """Restore a scenario's original inventory and clear all decisions."""
    return engine.reset(preset_id=preset_id)


@router.post(
    "/transfers/{proposal_id}/action",
    response_model=NetworkAnalysisResponse,
    dependencies=[Depends(require_approver)],
    tags=["decisions"],
)
def act_on_transfer(
    proposal_id: Annotated[str, Path(pattern=TRANSFER_ID_PATTERN)],
    payload: TransferActionRequest,
    engine: EngineDep,
) -> NetworkAnalysisResponse:
    """Approve, reject, edit quantity or execute (simulate dispatch of) a transfer."""
    return engine.apply_transfer_action(proposal_id, payload.action, payload.quantity)


@router.post(
    "/procurement/{rec_id}/action",
    response_model=NetworkAnalysisResponse,
    dependencies=[Depends(require_approver)],
    tags=["decisions"],
)
def act_on_procurement(
    rec_id: Annotated[str, Path(pattern=PROCUREMENT_ID_PATTERN)],
    payload: ProcurementActionRequest,
    engine: EngineDep,
) -> NetworkAnalysisResponse:
    """Approve or reject a purchase recommendation."""
    return engine.apply_procurement_action(rec_id, payload.action)


@router.post("/copilot", response_model=CopilotResponse, tags=["ai"])
def ask_copilot(payload: CopilotRequest, engine: EngineDep, copilot: CopilotDep) -> CopilotResponse:
    """Ask the context-aware assistant (Gemini, with rule-engine fallback) about the current analysis."""
    return copilot.answer(payload.question, engine.get_current_analysis(), payload.context)


@router.get("/export/plan.csv", tags=["decisions"], response_class=Response)
def export_plan(engine: EngineDep) -> Response:
    """Download the current transfer + purchase plan for authorised staff."""
    return Response(
        content=build_plan_csv(engine.get_current_analysis()),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="medsupply-action-plan.csv"'},
    )
