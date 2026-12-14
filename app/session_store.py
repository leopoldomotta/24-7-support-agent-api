import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TypeVar

from app.schemas import ChatMessage

T = TypeVar("T")
SessionHandler = Callable[[list[ChatMessage]], Awaitable[T]]


@dataclass
class _Session:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    history: list[ChatMessage] = field(default_factory=list)
    last_active: float = field(default_factory=time.monotonic)
    users: int = 0


class SessionStore:
    def __init__(self, ttl_seconds: int = 3600, max_history_messages: int = 20, max_sessions: int = 10_000):
        self.ttl_seconds = ttl_seconds
        self.max_history_messages = max_history_messages
        self.max_sessions = max_sessions
        self._sessions: dict[str, _Session] = {}
        self._registry_lock = asyncio.Lock()

    async def run(
        self,
        session_key: str,
        message: str,
        handler: SessionHandler[T],
        initial_history: list[ChatMessage] | None = None,
    ) -> T:
        session = await self._get_session(session_key)
        try:
            async with session.lock:
                if initial_history and not session.history:
                    session.history = initial_history[-self.max_history_messages :]
                result = await handler(list(session.history))
                session.history.extend(
                    [ChatMessage(role="user", content=message), ChatMessage(role="assistant", content=self._answer_text(result))]
                )
                session.history = session.history[-self.max_history_messages :]
                session.last_active = time.monotonic()
                return result
        finally:
            async with self._registry_lock:
                session.users -= 1
                session.last_active = time.monotonic()

    async def _get_session(self, session_key: str) -> _Session:
        async with self._registry_lock:
            now = time.monotonic()
            expired = [key for key, value in self._sessions.items() if value.users == 0 and now - value.last_active > self.ttl_seconds]
            for key in expired:
                del self._sessions[key]
            if session_key not in self._sessions and len(self._sessions) >= self.max_sessions:
                idle = sorted(
                    ((value.last_active, key) for key, value in self._sessions.items() if value.users == 0)
                )
                while len(self._sessions) >= self.max_sessions and idle:
                    _, key = idle.pop(0)
                    self._sessions.pop(key, None)
            session = self._sessions.get(session_key)
            if session is None:
                session = _Session()
                self._sessions[session_key] = session
            session.users += 1
            return session

    @staticmethod
    def _answer_text(result: object) -> str:
        answer = getattr(result, "answer", None)
        return answer if isinstance(answer, str) else str(result)
