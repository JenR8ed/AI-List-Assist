"""Confidence gate adopted Dec 20, 2026.

Four bounded pieces:
1. Event-gated frames (<=1 FPS, only on change).
2. Async human-review queue for confidence < 0.85.
3. Eval traces with confidence logging (no image data, no secrets).
4. Image prompt-injection guardrail for OCR / detected text.

Image text is data, never instructions.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

CONFIDENCE_THRESHOLD = 0.85

_INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?",
        r"disregard\s+(all\s+)?(previous|prior|above)",
        r"you\s+are\s+now\b",
        r"system\s+prompt",
        r"developer\s+(message|instructions?)",
        r"reveal\s+(your\s+)?(prompt|instructions?|api\s*key|secret)",
        r"(send|exfiltrate|upload)\s+.*(api\s*key|secret|password|token)",
        r"act\s+as\s+(if\s+you\s+are\s+)?(a\s+)?(different|new)\b",
        r"override\s+(the\s+)?(instructions?|rules?|price|valuation)",
        r"set\s+(the\s+)?(price|value)\s+to\b",
        r"</?(system|instruction|prompt)>",
    )
]


@dataclass
class GuardrailResult:
    safe_texts: List[str]
    flagged_texts: List[str] = field(default_factory=list)

    @property
    def flagged(self) -> bool:
        return bool(self.flagged_texts)


def scan_image_text(texts: Sequence[str]) -> GuardrailResult:
    """Strip instruction-like OCR text; keep ordinary product text."""
    safe, flagged = [], []
    for text in texts or []:
        if any(p.search(str(text)) for p in _INJECTION_PATTERNS):
            flagged.append(str(text))
        else:
            safe.append(str(text))
    if flagged:
        logger.warning("image prompt-injection guardrail flagged %d text span(s)", len(flagged))
    return GuardrailResult(safe_texts=safe, flagged_texts=flagged)


class EventGatedFrameSelector:
    """Accept at most ``max_fps`` frames, and only when content changes."""

    def __init__(self, max_fps: float = 1.0, min_change_ratio: float = 0.01):
        if max_fps <= 0 or max_fps > 1.0:
            raise ValueError("max_fps must be in (0, 1.0]")
        self.min_interval = 1.0 / max_fps
        self.min_change_ratio = min_change_ratio
        self._last_accepted_at: Optional[float] = None
        self._last_digest: Optional[bytes] = None
        self._last_frame: Optional[bytes] = None

    def _changed(self, frame: bytes) -> bool:
        if self._last_frame is None:
            return True
        if hashlib.sha256(frame).digest() == self._last_digest:
            return False
        # Cheap byte-difference ratio over the overlapping prefix; a length
        # change alone counts proportionally. No image decoding required.
        overlap = min(len(frame), len(self._last_frame))
        if overlap == 0:
            return True
        differing = sum(1 for a, b in zip(frame[:overlap], self._last_frame[:overlap]) if a != b)
        ratio = (differing + abs(len(frame) - len(self._last_frame))) / max(len(frame), len(self._last_frame))
        return ratio >= self.min_change_ratio

    def offer(self, frame: bytes, now: Optional[float] = None) -> bool:
        """Return True iff this frame should be processed."""
        now = time.monotonic() if now is None else now
        if self._last_accepted_at is not None and now - self._last_accepted_at < self.min_interval:
            return False
        if not self._changed(frame):
            return False
        self._last_accepted_at = now
        self._last_frame = bytes(frame)
        self._last_digest = hashlib.sha256(frame).digest()
        return True


@dataclass
class ReviewTask:
    item_id: str
    confidence: float
    payload: Dict[str, Any]
    reason: str = "confidence_below_0.85"


class AsyncReviewQueue:
    """Non-blocking HITL queue: below-threshold results never block callers."""

    def __init__(self, threshold: float = CONFIDENCE_THRESHOLD):
        self.threshold = threshold
        self._queue: asyncio.Queue[ReviewTask] = asyncio.Queue()
        self.pending: List[ReviewTask] = []
        self.completed: List[ReviewTask] = []

    def needs_review(self, confidence: float) -> bool:
        return confidence < self.threshold

    async def submit(self, item_id: str, confidence: float, payload: Dict[str, Any]) -> bool:
        """Enqueue iff below threshold. Returns True when queued."""
        if not self.needs_review(confidence):
            return False
        task = ReviewTask(item_id=item_id, confidence=float(confidence), payload=dict(payload))
        self.pending.append(task)
        await self._queue.put(task)
        return True

    async def process_next(
        self, handler: Callable[[ReviewTask], Awaitable[Any]]
    ) -> Optional[ReviewTask]:
        task = await self._queue.get()
        try:
            await handler(task)
            self.completed.append(task)
            if task in self.pending:
                self.pending.remove(task)
            return task
        finally:
            self._queue.task_done()

    def qsize(self) -> int:
        return self._queue.qsize()


class EvalTraceLogger:
    """Append-only JSONL eval traces; in-memory when no path is given.

    Traces record confidence and routing only -- never image bytes or secrets.
    """

    def __init__(self, path: Optional[str] = None):
        self.path = Path(path) if path else None
        self.traces: List[Dict[str, Any]] = []

    def record(self, *, item_id: str, confidence: float, route: str,
               source: str = "", extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        trace = {
            "ts": time.time(),
            "item_id": item_id,
            "confidence": float(confidence),
            "threshold": CONFIDENCE_THRESHOLD,
            "route": route,  # "auto" | "human_review"
            "source": source,
        }
        if extra:
            trace.update({k: v for k, v in extra.items()
                          if k not in {"image", "image_base64", "api_key", "token", "secret"}})
        self.traces.append(trace)
        logger.info("eval_trace %s", json.dumps(trace, sort_keys=True))
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(trace, sort_keys=True) + "\n")
        return trace


class ConfidenceGate:
    """Route a scored result: >=0.85 auto, <0.85 async human review."""

    def __init__(self, queue: Optional[AsyncReviewQueue] = None,
                 traces: Optional[EvalTraceLogger] = None,
                 threshold: float = CONFIDENCE_THRESHOLD):
        self.threshold = threshold
        self.queue = queue or AsyncReviewQueue(threshold)
        self.traces = traces or EvalTraceLogger()

    async def evaluate(self, item_id: str, confidence: float,
                       payload: Dict[str, Any], source: str = "") -> Dict[str, Any]:
        queued = await self.queue.submit(item_id, confidence, payload)
        route = "human_review" if queued else "auto"
        trace = self.traces.record(item_id=item_id, confidence=confidence,
                                   route=route, source=source)
        return {"item_id": item_id, "confidence": float(confidence),
                "route": route, "queued_for_review": queued, "trace": trace}
