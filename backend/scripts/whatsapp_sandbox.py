"""Single-phone, local-intent Sandbox listener. Never tunnel the main API."""

import re
import sys
from getpass import getpass
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI

from app.api.v1.conversation import whatsapp_webhook
from app.core.config import Settings
from app.core.question_limits import QuestionLimits
from app.services.conversation.evidence import AfyaHerEvidenceService
from app.services.conversation.factory import build_conversation_router
from app.services.conversation.twilio import conversation_key

PATH = "/api/v1/channels/whatsapp/webhook"


class InvalidPhone(ValueError):
    """The hidden prompt needs an international number."""


def sandbox_app(settings: Settings, phone: str) -> FastAPI:
    url = urlsplit(settings.twilio_webhook_url)
    secret = settings.conversation_id_secret.get_secret_value()
    if (
        not settings.whatsapp_enabled
        or settings.dev_evidence_enabled
        or settings.intent_recognizer != "local"
        or not settings.twilio_auth_token.get_secret_value()
        or len(secret) < 32
        or url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.path != PATH
        or url.query
        or url.fragment
    ):
        raise ValueError("Check the Stage 1 sandbox settings")
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
        raise InvalidPhone
    app = FastAPI(
        openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False
    )
    app.state.allowed_sender = conversation_key(secret, "whatsapp:" + phone)
    app.state.settings = settings
    app.state.conversation = build_conversation_router(settings)
    # No fiction and no unreviewed text: the shared engine with development
    # answers off can only answer from approved evidence, or abstain.
    if (
        not isinstance(app.state.conversation.evidence, AfyaHerEvidenceService)
        or settings.dev_evidence_enabled
    ):
        raise ValueError("Sandbox requires the shared engine without dev evidence")
    app.add_middleware(QuestionLimits)
    app.add_api_route(PATH, whatsapp_webhook, methods=["POST"])
    return app


def main() -> None:
    if not sys.stdin.isatty():
        raise SystemExit("Run from a private interactive terminal")
    try:
        # Explicit launcher opt-in applies to this one process only.
        settings = Settings(
            whatsapp_enabled=True,
            conversation_enabled=False,
            intent_recognizer="local",
            dev_evidence_enabled=False,
        )
    except ValueError:
        raise SystemExit("Check backend settings") from None
    try:
        app = sandbox_app(settings, getpass("Own WhatsApp number (+countrycode…): "))
    except InvalidPhone:
        raise SystemExit("Use + and country code, digits only, no spaces") from None
    except ValueError:
        raise SystemExit("Check Sandbox URL and credentials") from None
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8011,
        proxy_headers=False,
        access_log=False,
        ws="none",
        server_header=False,
    )


if __name__ == "__main__":
    main()
