"""Temporary, process-local conversation state.

What is kept, per opaque conversation id: the selected topic, the guided-flow step,
the last-activity time and a bounded list of recently processed message ids (for
duplicate webhook deliveries). What is never kept: message text, answers, phone
numbers or any health narrative. Everything expires after ``ttl_seconds`` of
inactivity and is lost on restart; there is no disk or database.

Limits: one process only (a second worker would not share state or duplicate
detection), and the store is capped so it cannot grow without bound.
"""

from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from time import monotonic

from app.schemas.educational import Topic


class Step(StrEnum):
    START = "start"
    AWAITING_TOPIC = "awaiting_topic"
    AWAITING_QUESTION = "awaiting_question"


@dataclass
class ConversationState:
    topic: Topic | None = None
    step: Step = Step.START
    updated_at: float = 0.0
    message_ids: deque[str] = field(default_factory=lambda: deque(maxlen=50))


class ConversationStore:
    def __init__(
        self,
        ttl_seconds: float = 1800,
        max_conversations: int = 1000,
        clock: Callable[[], float] = monotonic,
    ):
        self.ttl_seconds = ttl_seconds
        self.max_conversations = max_conversations
        self._clock = clock
        self._states: OrderedDict[str, ConversationState] = OrderedDict()

    def __len__(self) -> int:
        self._expire()
        return len(self._states)

    def _expire(self) -> None:
        cutoff = self._clock() - self.ttl_seconds
        # Ordered by last activity, so stop at the first live conversation.
        while self._states:
            key, state = next(iter(self._states.items()))
            if state.updated_at > cutoff:
                break
            del self._states[key]

    def get(self, conversation_id: str) -> ConversationState:
        """Return live state (a fresh one if none or expired); does not save it."""
        self._expire()
        return self._states.get(conversation_id) or ConversationState()

    def claim(self, conversation_id: str, message_id: str) -> bool:
        """Record a message id; False when it was already processed (a duplicate).

        Claiming happens before processing, so a retry that arrives while the first
        delivery is still running is also treated as a duplicate.
        """
        state = self.get(conversation_id)
        if message_id in state.message_ids:
            return False
        state.message_ids.append(message_id)
        self.save(conversation_id, state)
        return True

    def save(self, conversation_id: str, state: ConversationState) -> None:
        state.updated_at = self._clock()
        self._states[conversation_id] = state
        self._states.move_to_end(conversation_id)
        while len(self._states) > self.max_conversations:
            self._states.popitem(last=False)

    def forget(self, conversation_id: str) -> None:
        self._states.pop(conversation_id, None)
