"""Background worker for long-running operations.

A modular monolith with one in-process worker pool: no broker, no microservice.
Every job writes staged progress events to the database so the UI can poll, and
supports cooperative cancellation (used by the COLMAP process wrapper too).
"""
from __future__ import annotations

import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from .. import db
from ..config import get_settings


class JobContext:
    def __init__(self, job_id: str, project_id: str | None, run_id: str | None = None):
        self.job_id = job_id
        self.project_id = project_id
        self.run_id = run_id
        self.cancel_event = threading.Event()
        self._db_path = get_settings().db_path

    # ------------------------------------------------------------------ events
    def progress(self, stage: str, progress: float, message: str, level: str = "info") -> None:
        pct = max(0.0, min(100.0, float(progress) * 100.0))
        now = db.utcnow()
        with db.session(self._db_path) as conn:
            db.update(
                conn, "processing_jobs", "id", self.job_id,
                {"status": "running", "stage": stage, "progress": pct, "message": message[:500], "updated_at": now},
            )
            db.insert(conn, "job_events", {
                "job_id": self.job_id, "stage": stage, "progress": pct,
                "message": message[:2000], "level": level, "created_at": now,
            })

    def log(self, stage: str, message: str, level: str = "info") -> None:
        now = db.utcnow()
        with db.session(self._db_path) as conn:
            db.insert(conn, "job_events", {
                "job_id": self.job_id, "stage": stage, "progress": -1.0,
                "message": message[:4000], "level": level, "created_at": now,
            })

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def raise_if_cancelled(self, stage: str) -> None:
        if self.cancel_event.is_set():
            raise Cancelled(stage)


class Cancelled(Exception):
    def __init__(self, stage: str):
        super().__init__(f"cancelled during {stage}")
        self.stage = stage


class JobRunner:
    def __init__(self) -> None:
        self._executor: ThreadPoolExecutor | None = None
        self._lock = threading.Lock()
        self._contexts: dict[str, JobContext] = {}

    def _pool(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(
                max_workers=get_settings().worker_threads, thread_name_prefix="atlas-job"
            )
        return self._executor

    def create_job(self, project_id: str | None, kind: str, run_id: str | None = None) -> JobContext:
        job_id = db.new_id()
        now = db.utcnow()
        with db.session(get_settings().db_path) as conn:
            db.insert(conn, "processing_jobs", {
                "id": job_id, "project_id": project_id, "run_id": run_id, "kind": kind,
                "status": "queued", "stage": "queued", "progress": 0.0,
                "message": "queued", "created_at": now, "updated_at": now,
            })
        ctx = JobContext(job_id, project_id, run_id)
        with self._lock:
            self._contexts[job_id] = ctx
        return ctx

    def submit(self, ctx: JobContext, fn: Callable[[JobContext], Any]) -> str:
        self._pool().submit(self._wrapper, ctx, fn)
        return ctx.job_id

    def _wrapper(self, ctx: JobContext, fn: Callable[[JobContext], Any]) -> None:
        db_path = get_settings().db_path
        now = db.utcnow()
        with db.session(db_path) as conn:
            db.update(conn, "processing_jobs", "id", ctx.job_id,
                      {"status": "running", "updated_at": now})
        try:
            fn(ctx)
            with db.session(db_path) as conn:
                db.update(conn, "processing_jobs", "id", ctx.job_id,
                          {"status": "completed", "progress": 100.0, "stage": "done",
                           "message": "completed", "updated_at": db.utcnow()})
        except Cancelled:
            with db.session(db_path) as conn:
                now_done = db.utcnow()
                db.update(conn, "processing_jobs", "id", ctx.job_id,
                          {"status": "cancelled", "message": "cancelled by user", "updated_at": now_done})
                if ctx.run_id:
                    db.update(conn, "reconstruction_runs", "id", ctx.run_id,
                              {"status": "cancelled", "finished_at": now_done})
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            trace = traceback.format_exc()[-4000:]
            with db.session(db_path) as conn:
                now_done = db.utcnow()
                db.update(conn, "processing_jobs", "id", ctx.job_id,
                          {"status": "failed", "error": detail, "message": detail[:500],
                           "updated_at": now_done})
                if ctx.run_id:
                    db.update(conn, "reconstruction_runs", "id", ctx.run_id,
                              {"status": "failed", "error": detail, "finished_at": now_done})
                db.insert(conn, "job_events", {
                    "job_id": ctx.job_id, "stage": "error", "progress": -1.0,
                    "message": trace, "level": "error", "created_at": now_done,
                })
        finally:
            with self._lock:
                self._contexts.pop(ctx.job_id, None)

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            ctx = self._contexts.get(job_id)
        if ctx is None:
            return False
        ctx.cancel_event.set()
        return True


job_runner = JobRunner()
