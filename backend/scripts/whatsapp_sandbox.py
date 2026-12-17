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
from app.services.conversation.evidence import MockEvidenceService
from app.services.conversation.factory import build_conversation_router
from app.services.conversation.twilio import conversation_key

PATH = "/api/v1/channels/whatsapp/webhook"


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
        raise ValueError("Enter your own number in international format")
    app = FastAPI(
        openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False
    )
    app.state.allowed_sender = conversation_key(secret, "whatsapp:" + phone)
    app.state.settings = settings
    app.state.conversation = build_conversation_router(settings)
    if not isinstance(app.state.conversation.evidence, MockEvidenceService):
        raise ValueError("Sandbox requires fictional evidence")
    app.add_middleware(QuestionLimits)
    app.add_api_route(PATH, whatsapp_webhook, methods=["POST"])
    return app


def main() -> None:
    if not sys.stdin.isatty():
        raise SystemExit("Run from a private interactive terminal")
    try:
        app = sandbox_app(Settings(), getpass("Own WhatsApp number (+countrycode…): "))
    except ValueError:
        raise SystemExit("Check Sandbox settings and international number") from None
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
