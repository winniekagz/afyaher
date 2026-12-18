"""Twilio WhatsApp channel adapter: authentication, parsing and TwiML replies.

Signature (Twilio "Validating requests are coming from Twilio"): take the full
public webhook URL, append each POST parameter name and value sorted by name with
no delimiters, HMAC-SHA1 it with the account auth token, base64-encode, and compare
with the ``X-Twilio-Signature`` header.

The URL is the one configured in Twilio, taken from settings, not rebuilt from the
incoming request: behind a tunnel or proxy the local scheme, host and port differ
from what Twilio signed. Only form-encoded bodies are accepted; JSON webhooks use a
different (bodySHA256) scheme that is not implemented.
"""

import base64
import hashlib
import hmac
from urllib.parse import parse_qsl
from xml.sax.saxutils import escape

from app.schemas.conversation import ConversationCitation, ConversationReply


def twilio_signature(auth_token: str, url: str, params: list[tuple[str, str]]) -> str:
    payload = url + "".join(name + value for name, value in sorted(params))
    digest = hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def valid_signature(
    auth_token: str, url: str, params: list[tuple[str, str]], header: str | None
) -> bool:
    if not auth_token or not url or not header:
        return False
    expected = twilio_signature(auth_token, url, params)
    return hmac.compare_digest(expected.encode(), header.encode())


def parse_form(body: bytes) -> list[tuple[str, str]] | None:
    """Decode a form body; None when it is not valid UTF-8 form data."""
    try:
        return parse_qsl(
            body.decode("utf-8"),
            keep_blank_values=True,
            strict_parsing=bool(body),
            max_num_fields=100,
        )
    except ValueError:
        return None


def conversation_key(secret: str, sender: str) -> str:
    """Opaque, stable id for a sender; the phone number itself is never kept."""
    digest = hmac.new(secret.encode(), sender.encode(), hashlib.sha256).hexdigest()
    return f"wa_{digest[:40]}"


def _citation_line(citation: ConversationCitation) -> str:
    return f"- {citation.title}: {citation.url}"


def render_whatsapp(reply: ConversationReply) -> str:
    """Plain-text WhatsApp body; quick replies become a text hint."""
    parts = [reply.text]
    if reply.citations:
        parts.append("Sources:\n" + "\n".join(map(_citation_line, reply.citations)))
    if reply.quick_replies:
        parts.append("Reply: " + " | ".join(reply.quick_replies))
    # Twilio's WhatsApp body limit: drop optional parts, never cut the reply text
    # (which the contract already caps at 1600 characters).
    body = "\n\n".join(parts)
    if len(body) > 1600 and reply.quick_replies:
        body = "\n\n".join(parts[:-1])
    if len(body) <= 1600:
        return body
    # An answer is never sent without its sources.
    return "Sorry, that answer is too long for WhatsApp. Reply MENU to continue."


def twiml(message: str | None) -> str:
    if not message:
        return '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
    return (
        '<?xml version="1.0" encoding="UTF-8"?><Response><Message>'
        f"{escape(message)}</Message></Response>"
    )
