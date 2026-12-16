from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.conversation import router as conversation_router
from app.api.v1.education import router as education_router
from app.api.v1.health import router as health_router
from app.api.v1.knowledge import router as knowledge_router
from app.api.v1.questions import router as questions_router
from app.core.config import Settings
from app.core.question_limits import QuestionLimits
from app.services.conversation.factory import build_conversation_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(
        title="AfyaHer private prototype API",
        version="0.1.0",
        description=(
            "Private reproductive-health education engineering prototype for adults "
            "18+. Use synthetic inputs only. This API does not diagnose, assess "
            "symptoms, provide treatment, or perform emergency screening.\n\n"
            "The education endpoint remains an unavailable stub. The separate "
            "knowledge search endpoint returns only provenance-checked approved "
            "passage candidates; it does not generate answers or assess claim support. "
            "Health reports liveness only.\n\n"
            "These docs do not establish clinical validation or approval for "
            "public use. Do not enter real health information or secrets."
        ),
        openapi_tags=[
            {
                "name": "knowledge",
                "description": (
                    "Source metadata and passage retrieval candidates; a search "
                    "match is not evidence sufficiency or claim support."
                ),
            },
            {"name": "health", "description": "API liveness, not clinical readiness."},
            {
                "name": "education",
                "description": "Validated educational requests; currently unavailable.",
            },
        ],
        swagger_ui_parameters={"displayRequestDuration": True},
    )
    app.state.settings = settings
    app.state.conversation = build_conversation_router(settings)
    app.add_middleware(QuestionLimits)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    app.include_router(health_router)
    app.include_router(education_router)
    app.include_router(knowledge_router)
    app.include_router(questions_router)
    app.include_router(conversation_router)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(
        _request: Request, _error: RequestValidationError
    ) -> JSONResponse:
        # Default framework errors can echo sensitive values and unexpected keys.
        return JSONResponse(
            status_code=422,
            content={
                "detail": [
                    {
                        "type": "request_validation",
                        "msg": "Invalid request. Check fields, types and limits.",
                    }
                ]
            },
            headers={"Cache-Control": "no-store"},
        )

    return app


app = create_app()
