"""Real-time pipeline event broadcaster for WebSocket and SSE clients."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from app.schemas.models import PipelineEvent


class EventBroadcaster:
    """In-process pub/sub broadcaster keyed by run_id (and '*' for global listeners)."""

    def __init__(self) -> None:
        self._subscribers: Dict[str, Set[asyncio.Queue[PipelineEvent]]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def subscribe(self, run_id: str = "*") -> asyncio.Queue[PipelineEvent]:
        queue: asyncio.Queue[PipelineEvent] = asyncio.Queue(maxsize=256)
        async with self._lock:
            self._subscribers[run_id].add(queue)
        return queue

    async def unsubscribe(self, run_id: str, queue: asyncio.Queue[PipelineEvent]) -> None:
        async with self._lock:
            self._subscribers[run_id].discard(queue)

    async def publish(
        self,
        event_type: str,
        run_id: str,
        message: str,
        *,
        stage: Optional[str] = None,
        status: Optional[str] = None,
        progress_percent: Optional[float] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> PipelineEvent:
        event = PipelineEvent(
            event_type=event_type,
            run_id=run_id,
            stage=stage,
            status=status,
            message=message,
            progress_percent=progress_percent,
            payload=payload or {},
            timestamp=datetime.now(timezone.utc),
        )
        async with self._lock:
            targets: List[asyncio.Queue[PipelineEvent]] = list(self._subscribers.get(run_id, ())) + list(
                self._subscribers.get("*", ())
            )
        for q in targets:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass
        return event


_broadcaster = EventBroadcaster()


def get_broadcaster() -> EventBroadcaster:
    return _broadcaster
