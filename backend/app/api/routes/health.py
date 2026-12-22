"""Health check endpoint."""

from fastapi import APIRouter, Request

from backend.app.api.api_settings import APP_VERSION
from backend.app.api.dependencies import llm_provider_configured, retrieval_service_available
from backend.app.api.schemas.responses import HealthResponse


router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Check API and service availability",
    description=(
        "Reports whether the API process is responsive, the configured retrieval "
        "index is available, and remote LLM credentials are configured. It never "
        "returns credential values."
    ),
)
def health(request: Request) -> HealthResponse:
    return HealthResponse(
        version=APP_VERSION,
        retrieval_service_available=retrieval_service_available(request),
        llm_provider_configured=llm_provider_configured(),
    )
