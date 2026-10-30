"""The Project 3 pipeline: System 1 (Laya decision) -> System 2 (SmolLM generation).

1. Laya scores the input against the configured labels (fast, probabilistic).
2. If the top label's confidence >= threshold it is used as the route; otherwise the
   route becomes "uncertain" and the LLM is told to ask a clarifying question.
3. SmolLM generates the reply with a route-specific instruction.
Each stage degrades gracefully: an engine failure is reported in `errors` and the
pipeline returns whatever it could compute instead of failing the whole request.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone

import httpx

from .config import Settings
from .engines import EngineError, Engines

log = logging.getLogger("consumer.pipeline")

UNCERTAIN_INSTRUCTION = ("The intent of the message is unclear. Ask one short clarifying question "
                         "before answering.")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Pipeline:
    def __init__(self, settings: Settings, engines: Engines) -> None:
        self.s = settings
        self.engines = engines

    def build_messages(self, text: str, route: str, confidence: float | None) -> list[dict]:
        instruction = UNCERTAIN_INSTRUCTION if route == "uncertain" else self.s.routes.get(
            route, self.s.routes.get("other", "Reply helpfully and briefly."))
        conf = f" (confidence {confidence:.0%})" if confidence is not None else ""
        system = f"{self.s.system_prompt}\nThe message was classified as '{route}'{conf}. {instruction}"
        return [{"role": "system", "content": system}, {"role": "user", "content": text}]

    async def run(self, text: str, labels: list[str] | None = None, generate: bool = True) -> dict:
        text = text[: self.s.max_input_chars]
        labels = labels or self.s.labels
        result: dict = {"input": text, "decision": None, "route": None, "generation": None,
                        "errors": [], "timings_ms": {}, "created_at": _now()}

        t0 = time.perf_counter()
        try:
            decision = await self.engines.classify(text, labels)
            result["decision"] = decision
            conf = float(decision.get("confidence", 0.0))
            result["route"] = decision["label"] if conf >= self.s.confidence_threshold else "uncertain"
        except EngineError as exc:
            result["errors"].append(str(exc))
            result["route"] = "unclassified"
        result["timings_ms"]["decision"] = round((time.perf_counter() - t0) * 1000, 1)

        if generate:
            t1 = time.perf_counter()
            conf = result["decision"]["confidence"] if result["decision"] else None
            route = result["route"] if result["route"] != "unclassified" else "other"
            try:
                result["generation"] = await self.engines.chat(
                    self.build_messages(text, route, conf), self.s.llm_max_tokens, self.s.llm_temperature)
            except EngineError as exc:
                result["errors"].append(str(exc))
            result["timings_ms"]["generation"] = round((time.perf_counter() - t1) * 1000, 1)

        result["timings_ms"]["total"] = round((time.perf_counter() - t0) * 1000, 1)
        # Flat aliases used by the UI spec (ai-consumer-app-design v1.1.0, section 3).
        result["confidence"] = result["decision"]["confidence"] if result["decision"] else None
        result["classification"] = result["decision"]
        result["response"] = result["generation"]["text"] if result["generation"] else None
        result["status"] = "ok" if not result["errors"] else (
            "partial" if (result["decision"] or result["generation"]) else "failed")
        return result


class JobQueue:
    """In-memory async job queue: POST input -> job id; worker(s) push results.

    Bounded queue (back-pressure -> HTTP 429) and bounded retention (oldest jobs evicted),
    so memory stays inside the 150M container limit. Optional webhook push of results.
    """

    def __init__(self, settings: Settings, pipeline: Pipeline) -> None:
        self.s = settings
        self.pipeline = pipeline
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=settings.job_queue_max)
        self.jobs: OrderedDict[str, dict] = OrderedDict()
        self._workers: list[asyncio.Task] = []
        self._webhook = httpx.AsyncClient(timeout=10.0) if settings.output_webhook_url else None

    def start(self) -> None:
        for i in range(max(1, self.s.job_workers)):
            self._workers.append(asyncio.create_task(self._worker(i)))

    async def stop(self) -> None:
        for w in self._workers:
            w.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        if self._webhook:
            await self._webhook.aclose()

    def submit(self, text: str, labels: list[str] | None, generate: bool) -> dict:
        job_id = uuid.uuid4().hex
        job = {"id": job_id, "status": "queued", "created_at": _now(),
               "request": {"text": text, "labels": labels, "generate": generate}, "result": None}
        self.queue.put_nowait(job_id)  # raises asyncio.QueueFull -> 429 in the API
        self.jobs[job_id] = job
        while len(self.jobs) > self.s.job_retention:
            self.jobs.popitem(last=False)
        return job

    def get(self, job_id: str) -> dict | None:
        return self.jobs.get(job_id)

    def stats(self) -> dict:
        counts: dict[str, int] = {}
        for j in self.jobs.values():
            counts[j["status"]] = counts.get(j["status"], 0) + 1
        return {"queued": self.queue.qsize(), "capacity": self.s.job_queue_max, "by_status": counts}

    async def _worker(self, n: int) -> None:
        while True:
            job_id = await self.queue.get()
            job = self.jobs.get(job_id)
            try:
                if job is None:
                    continue
                job["status"] = "running"
                req = job["request"]
                job["result"] = await self.pipeline.run(req["text"], req["labels"], req["generate"])
                job["status"] = "done" if job["result"]["status"] != "failed" else "failed"
                job["finished_at"] = _now()
                await self._push(job)
            except Exception as exc:  # noqa: BLE001 - a worker must never die
                log.exception("job %s crashed", job_id)
                if job is not None:
                    job["status"] = "failed"
                    job["error"] = str(exc)
            finally:
                self.queue.task_done()

    async def _push(self, job: dict) -> None:
        if not self._webhook:
            return
        try:
            await self._webhook.post(self.s.output_webhook_url, json=job)
        except httpx.HTTPError as exc:
            log.warning("webhook push failed for job %s: %s", job["id"], exc)
            job["webhook_error"] = str(exc)
