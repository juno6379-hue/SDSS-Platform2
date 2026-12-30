"""Durable, explicitly initiated DataHub jobs for the loopback operator API."""

import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager

from .collection_pipeline import utcnow, worker_lock
from .collection_sources import CollectionBlocked

RECOVERABLE = {"OSError", "COLLECTION_WORKSPACE_IO_FAILED", "PROVIDER_HTTP_429"}


class CollectionJobs:
    def __init__(self, collection):
        self.collection = collection
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="datahub-operator")
        self.database = collection.workspace / "collection-jobs.sqlite3"

    @contextmanager
    def transaction(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.database, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("""
                CREATE TABLE IF NOT EXISTS collection_job (
                    plan_id TEXT PRIMARY KEY, state TEXT NOT NULL, max_bytes INTEGER NOT NULL,
                    approved_at TEXT NOT NULL, failure TEXT
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS collection_event (
                    seq INTEGER PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES collection_job(plan_id),
                    state TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL
                )
            """)
            db.execute("BEGIN IMMEDIATE")
            yield db

    def transition(self, db, plan_id, previous, target, actor, *, failure=None):
        query = "UPDATE collection_job SET state=?, failure=? WHERE plan_id=? AND state=?"
        if db.execute(query, (target, failure, plan_id, previous)).rowcount != 1:
            raise CollectionBlocked("COLLECTION_JOB_STATE_CHANGED")
        self.event(db, plan_id, target, actor)

    @staticmethod
    def event(db, plan_id, state, actor):
        db.execute("INSERT INTO collection_event(plan_id,state,actor,at) VALUES(?,?,?,?)",
                   (plan_id, state, actor, utcnow()))

    @staticmethod
    def current(db, plan_id):
        return db.execute("SELECT * FROM collection_job WHERE plan_id=?", (plan_id,)).fetchone()

    def status(self, plan_id):
        self.collection.load(plan_id)
        if not self.database.exists():
            return None
        with self.transaction() as db:
            row = self.current(db, plan_id)
            if row is None:
                return None
            events = db.execute(
                "SELECT state, actor, at FROM collection_event WHERE plan_id=? ORDER BY seq", (plan_id,)
            ).fetchall()
        return dict(row) | {"events": [dict(event) for event in events]}

    def approve(self, plan_id, max_bytes, cap):
        directory, plan = self.collection.load(plan_id)
        if plan["status"] != "PLAN_READY" or not 0 < max_bytes <= cap:
            raise CollectionBlocked("COLLECTION_JOB_PLAN_OR_BUDGET_INVALID")
        if self.collection.status(plan_id).get("execution_started") or (directory / "authorization.json").exists():
            raise CollectionBlocked("COLLECTION_EXISTING_EXECUTION_REQUIRES_OWN_PLAN")
        with self.transaction() as db:
            if self.current(db, plan_id) is not None:
                raise CollectionBlocked("COLLECTION_JOB_ALREADY_APPROVED")
            db.execute("INSERT INTO collection_job VALUES(?,?,?,?,NULL)", (plan_id, "APPROVED", max_bytes, utcnow()))
            self.event(db, plan_id, "APPROVED", "OPERATOR")
        return self.status(plan_id)

    def act(self, plan_id, action):
        directory, _ = self.collection.load(plan_id)
        actor = "QC_REVIEWER" if action == "register" else "OPERATOR"
        dispatch = False
        with self.transaction() as db:
            row = self.current(db, plan_id)
            if row is None:
                raise CollectionBlocked("COLLECTION_JOB_NOT_APPROVED")
            state = row["state"]
            if action == "start" and state == "APPROVED":
                target, dispatch = "QUEUED", True
            elif action == "pause" and state in {"APPROVED", "QUEUED", "RUNNING"}:
                target = "PAUSE_REQUESTED" if state == "RUNNING" else "PAUSED"
            elif action == "resume" and (state in {"PAUSED", "QUEUED", "RUNNING", "PAUSE_REQUESTED"}
                                         or (state == "BLOCKED" and row["failure"] in RECOVERABLE
                                             and self.collection.status(plan_id).get("status")
                                             in {"RUNNING", "PAUSED", "BLOCKED"})):
                with worker_lock(directory / "job-worker.lock"):
                    target, dispatch = "QUEUED", True
                    if state in {"RUNNING", "PAUSE_REQUESTED"}:
                        self.transition(db, plan_id, state, "INTERRUPTED", "RECOVERY")
                        state = "INTERRUPTED"
            elif action == "register" and (state in {"QC_READY", "REGISTER_QUEUED", "REGISTERING"}
                                           or (state == "BLOCKED" and row["failure"] in RECOVERABLE)):
                receipt = self.collection.status(plan_id)
                if (receipt.get("status") not in {"STAGING_VALIDATED", "REGISTERED_PRIVATE"}
                        or receipt.get("qc", {}).get("status") not in {"PASS", "PASS_NATIVE_FILES"}):
                    raise CollectionBlocked("COLLECTION_QC_NOT_ELIGIBLE_FOR_REGISTRATION")
                with worker_lock(directory / "job-worker.lock"):
                    target, dispatch = "REGISTER_QUEUED", True
            else:
                raise CollectionBlocked("COLLECTION_JOB_ACTION_NOT_ALLOWED")
            self.transition(db, plan_id, state, target, actor)
        if dispatch:
            self.executor.submit(self.execute, plan_id, target)
        return self.status(plan_id)

    def execute(self, plan_id, queued):
        directory = self.collection.directory(plan_id)
        try:
            with worker_lock(directory / "job-worker.lock"):
                self.run_locked(plan_id, queued)
        except CollectionBlocked as error:
            if str(error) != "COLLECTION_WORKER_ALREADY_RUNNING":
                raise

    def run_locked(self, plan_id, queued):
        registering = queued == "REGISTER_QUEUED"
        running = "REGISTERING" if registering else "RUNNING"
        with self.transaction() as db:
            row = self.current(db, plan_id)
            if row is None or row["state"] != queued:
                return
            self.transition(db, plan_id, queued, running, "WORKER")
        reason = None
        try:
            if registering:
                receipt = self.collection.register_staged(plan_id)
                target = "REGISTERED_PRIVATE"
            else:
                receipt = self.collection.run(
                    plan_id, approval=f"operator-{plan_id}", max_bytes=row["max_bytes"],
                    stop=lambda: self.stop_requested(plan_id),
                )
                target = {"PAUSED": "PAUSED", "STAGING_VALIDATED": "QC_READY"}.get(receipt["status"], "BLOCKED")
                if target == "BLOCKED":
                    reason = (receipt.get("blockers") or ["COLLECTION_WORKER_BLOCKED"])[0]
        except Exception as error:
            target = "BLOCKED"
            reason = (str(error) if isinstance(error, CollectionBlocked) else
                      "COLLECTION_WORKSPACE_IO_FAILED" if isinstance(error, OSError) else type(error).__name__)
        if reason is not None and not re.fullmatch(r"[A-Za-z0-9_]{1,120}", reason):
            reason = "COLLECTION_JOB_FAILED"
        with self.transaction() as db:
            state = self.current(db, plan_id)["state"]
            if state == "PAUSE_REQUESTED":
                target = "PAUSED"
            self.transition(db, plan_id, state, target, "WORKER", failure=reason)

    def stop_requested(self, plan_id):
        with self.transaction() as db:
            return self.current(db, plan_id)["state"] == "PAUSE_REQUESTED"
