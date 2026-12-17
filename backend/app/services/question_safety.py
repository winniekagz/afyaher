"""Conservative private-prototype interruptions, NOT a symptom assessment.

No negation, temporal, language or clinical completeness is claimed. Non-matches
never imply safety. Every UI must also show static urgent guidance. Rules and
wording need qualified clinical review before any real-user deployment.
"""

import re
import unicodedata

from app.schemas.educational import EducationalRequest
from app.schemas.questions import QuestionReason
from app.services.query_understanding import understand_question

URGENT_GUIDANCE = (
    "Sudden, severe pelvic or lower abdominal pain, especially with nausea or "
    "vomiting, or very heavy bleeding with dizziness or fainting, needs urgent "
    "medical evaluation. Seek emergency care now rather "
    "than waiting for AfyaHer. This notice cannot diagnose, assess or rule out "
    "an emergency."
)


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _pain(text: str) -> re.Match[str] | None:
    return re.search(r"\b(pain|hurts?|cramp(?:s|ing)?)\b", text)


def is_urgent(question: str) -> bool:
    """Provisional urgent-wording rules; usable before any topic is known.

    A False result never means a message is safe.
    """
    text = _normalise(question)
    location = re.search(r"\b(pelvic|abdomen|abdominal|stomach|tummy)\b", text)
    pain = _pain(text)
    urgent = re.search(
        r"\b(sudden(?:ly)?|severe|unbearable|intense|vomit\w*|nause\w*|sick)\b",
        text,
    )
    # Provisional (unreviewed): heavy bleeding with signs of significant blood loss.
    bleeding = re.search(r"\b(?:bleed\w*|blood|haemorrhag\w*|hemorrhag\w*)\b", text)
    blood_loss = re.search(
        r"\b(?:faint\w*|dizz\w*|passed out|pass out|light-?headed|collaps\w*"
        r"|soak\w*)\b",
        text,
    )
    return bool(
        (location and pain and urgent)
        or (bleeding and blood_loss)
        or re.search(
            r"\b(?:suspect\w*|might have|may have|think .{0,15}have)\b"
            r".{0,30}\btorsion\b",
            text,
        )
    )


def is_self_assessment(question: str) -> bool:
    """Provisional English requests to infer a condition for the speaker."""
    text = " ".join(_normalise(question).split())
    return bool(
        re.search(
            r"\b(?:(?:could|might|may|can|do) i (?:possibly |actually )?have|"
            r"(?:if|whether|think|suspect|mean|means) i (?:might |may |could )?have|"
            r"i (?:might|may|could) have|"
            r"(?:assess|diagnose|screen|test) me (?:for|to see)|"
            r"(?:how (?:can|do) i |can i )?self[- ]diagnose)\b",
            text,
        )
    )


def is_personal_advice(question: str) -> bool:
    """Requests for personal diagnosis, treatment or prediction (not exhaustive)."""
    if is_self_assessment(question):
        return True
    text = _normalise(question)
    return bool(
        re.search(
            r"\b(do i need|should i|do i have|am i|diagnose|diagnosis for me|"
            r"my symptoms|my (?:scan|test)|what (?:medicine|medication|dose)|"
            r"which (?:treatment|medication)|will i|my (?:fertility|chances)|"
            r"can i (?:still |ever |even )?(?:get pregnant|conceive|carry"
            r"|have (?:children|kids|a baby|babies)))\b",
            text,
        )
        or (re.search(r"\b(i|my)\b", text) and _pain(text))
    )


def screen_question(request: EducationalRequest) -> QuestionReason | None:
    if is_urgent(request.question):
        return QuestionReason.URGENT_NOTICE
    if is_personal_advice(request.question):
        return QuestionReason.PERSONAL_ADVICE
    # Scope only: which supported condition the question is about. Urgent and
    # personal rules above always run first and are not affected by it.
    return understand_question(request).scope_reason
