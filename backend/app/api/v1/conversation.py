"""Experimental conversation endpoints; both return 404 unless enabled.

Thin adapters: they translate the channel's wire format into a
``ConversationRequest`` and back. All decisions are in the conversation router.
Never log message bodies, phone numbers or signatures here.
"""

import hmac
import logging
import re

from fastapi import APIRouter, HTTPException, Request, Response

from app.core.config import Settings
from app.schemas.conversation import (
    Channel,
    ConversationReply,
    ConversationRequest,
    ReplyKind,
)
from app.services.conversation.router import ConversationRouter
from app.services.conversation.twilio import (
    conversation_key,
    parse_form,
    render_whatsapp,
    twiml,
    valid_signature,
)

router = APIRouter(prefix="/api/v1", tags=["conversation"])
logger = logging.getLogger("afyaher.conversation")

MAX_WEBHOOK_BYTES = 16_384
MESSAGE_SID = re.compile(r"^[A-Z]{2}[0-9a-fA-F]{32}$")
NO_STORE = {"Cache-Control": "no-store"}


def _router(request: Request) -> ConversationRouter:
    conversation = request.app.state.conversation
    if conversation is None:
        raise HTTPException(status_code=404)
    return conversation


@router.post(
    "/conversation",
    response_model=ConversationReply,
    summary="Experimental channel-independent conversation turn (disabled)",
    description=(
        "Disabled unless CONVERSATION_ENABLED is set. Evidence comes from the "
        "shared engine behind /api/v1/questions. Message text is not stored or logged; "
        "temporary state holds only the selected topic and guided-flow step."
    ),
    responses={404: {"description": "Experiment disabled"}},
    # Experimental: not part of the published API contract until approved.
    include_in_schema=False,
)
async def converse(body: ConversationRequest, request: Request, response: Response):
    settings: Settings = request.app.state.settings
    if not settings.conversation_enabled or body.channel == Channel.WHATSAPP:
        # WhatsApp turns are accepted only through the signed webhook.
        raise HTTPException(status_code=404)
    response.headers.update(NO_STORE)
    return await _router(request).handle(body)


async def _read_limited(request: Request) -> bytes | None:
    declared = request.headers.get("content-length")
    if declared and (not declared.isdigit() or int(declared) > MAX_WEBHOOK_BYTES):
        return None
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_WEBHOOK_BYTES:
            return None
    return bytes(body)


def _xml(message: str | None) -> Response:
    return Response(twiml(message), media_type="application/xml", headers=NO_STORE)


@router.post(
    "/channels/whatsapp/webhook",
    include_in_schema=False,
)
async def whatsapp_webhook(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    if not settings.whatsapp_enabled:
        raise HTTPException(status_code=404)
    token = settings.twilio_auth_token.get_secret_value()
    secret = settings.conversation_id_secret.get_secret_value()
    if not (token and secret and settings.twilio_webhook_url):
        logger.error("whatsapp_misconfigured")
        raise HTTPException(status_code=503)
    content_type = request.headers.get("content-type", "")
    if not content_type.startswith("application/x-www-form-urlencoded"):
        raise HTTPException(status_code=415)
    raw = await _read_limited(request)
    if raw is None:
        raise HTTPException(status_code=413)
    params = parse_form(raw)
    if params is None:
        raise HTTPException(status_code=400)
    if not valid_signature(
        token,
        settings.twilio_webhook_url,
        params,
        request.headers.get("x-twilio-signature"),
    ):
        logger.warning("whatsapp_signature_rejected")
        raise HTTPException(status_code=403)

    form = dict(params)
    sender = form.get("From", "")
    sid = form.get("MessageSid", "")
    text = form.get("Body", "").strip()
    if not sender.startswith("whatsapp:") or not MESSAGE_SID.match(sid):
        raise HTTPException(status_code=400)
    cid = conversation_key(secret, sender)
    allowed = getattr(request.app.state, "allowed_sender", None)
    if allowed is not None and not hmac.compare_digest(cid, allowed):
        return _xml(None)
    # Twilio usually consumes STOP. Never route a forwarded opt-out to an intent.
    if text.casefold() == "stop" or form.get("OptOutType", "").upper() == "STOP":
        _router(request).store.forget(cid)
        return _xml(None)
    if not text:
        # Media and location messages are not downloaded or processed.
        return _xml("I can only read text messages. Reply HELP for options.")
    if len(text) > 2000:
        return _xml("That message is too long. Please send a shorter question.")

    reply = await _router(request).handle(
        ConversationRequest(
            channel=Channel.WHATSAPP,
            conversation_id=cid,
            message_id=sid,
            text=text,
        )
    )
    if reply.kind == ReplyKind.DUPLICATE:
        return _xml(None)
    return _xml(render_whatsapp(reply))
