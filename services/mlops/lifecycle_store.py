"""Append-only region-scoped candidate and deployment ledger."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from services.mlops.lifecycle_contracts import CandidateManifest, LifecycleBlocked
from services.results.registry import _json, _timestamp
from services.storage.store import LineageStore

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS candidate (
    institution TEXT NOT NULL, environment TEXT NOT NULL, id TEXT NOT NULL,
    model_id TEXT NOT NULL, version TEXT NOT NULL, scope TEXT NOT NULL,
    sensor TEXT NOT NULL, year INTEGER NOT NULL, banten INTEGER NOT NULL, west_java INTEGER NOT NULL,
    manifest_sha256 TEXT NOT NULL, manifest TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (institution, environment, id),
    UNIQUE (institution, environment, model_id, version)
);
CREATE TABLE IF NOT EXISTS candidate_event (
    institution TEXT NOT NULL, environment TEXT NOT NULL, candidate_id TEXT NOT NULL,
    revision INTEGER NOT NULL, request_id TEXT NOT NULL, request_digest TEXT NOT NULL,
    state TEXT NOT NULL, event_data TEXT NOT NULL,
    PRIMARY KEY (institution, environment, candidate_id, revision),
    UNIQUE (institution, environment, candidate_id, request_id),
    FOREIGN KEY (institution, environment, candidate_id)
      REFERENCES candidate(institution, environment, id)
);
CREATE TABLE IF NOT EXISTS deployment (
    institution TEXT NOT NULL, environment TEXT NOT NULL, slot TEXT NOT NULL,
    slot_revision INTEGER NOT NULL, id TEXT NOT NULL,
    candidate_id TEXT NOT NULL, event_data TEXT NOT NULL,
    PRIMARY KEY (institution, environment, slot, slot_revision),
    UNIQUE (institution, environment, id),
    FOREIGN KEY (institution, environment, candidate_id)
      REFERENCES candidate(institution, environment, id)
);
"""


def digest(value):
    return sha256(_json(value).encode()).hexdigest()


class LifecycleStore:
    storage = "sqlite"

    def __init__(self, path, environment, institution="local"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.environment = environment
        self.institution = institution
        with self.transaction() as connection:
            connection.executescript(SQLITE_SCHEMA)

    @contextmanager
    def transaction(self, *, write=False):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield conn
        finally:
            conn.close()

    def execute(self, conn, sql, values=()):
        return conn.execute(sql, (self.institution, self.environment, *values))

    def events(self, conn, candidate_id):
        return [
            json.loads(row["event_data"])
            for row in self.execute(
                conn,
                """SELECT event_data FROM candidate_event WHERE institution = ? AND environment = ?
                     AND candidate_id = ? ORDER BY revision""",
                (candidate_id,),
            )
        ]

    def candidates(self, conn, filters, limit):
        where = ["institution = ?", "environment = ?"]
        values = []
        for name in ("sensor", "year", "model_id"):
            if (value := filters.get(name)) is not None:
                where.append(name + " = ?")
                values.append(value)
        if region := filters.get("region"):
            where.append(("banten" if region == "banten" else "west_java") + " = 1")
        if state := filters.get("status"):
            where.append("""(SELECT CASE WHEN e.state = 'ACTIVE' AND candidate.id <> (
              SELECT d.candidate_id FROM deployment d WHERE d.institution = candidate.institution
              AND d.environment = candidate.environment AND d.slot = candidate.scope
              ORDER BY d.slot_revision DESC LIMIT 1) THEN 'SUPERSEDED' ELSE e.state END
              FROM candidate_event e WHERE
              e.institution = candidate.institution AND e.environment = candidate.environment
              AND e.candidate_id = candidate.id ORDER BY e.revision DESC LIMIT 1) = ?""")
            values.append(state)
        rows = self.execute(
            conn,
            "SELECT * FROM candidate WHERE "
            + " AND ".join(where)
            + " ORDER BY created_at DESC, id ASC LIMIT ?",
            (*values, limit),
        )
        return [self.summary(conn, row) for row in rows]

    def row(self, conn, candidate_id):
        row = self.execute(
            conn,
            "SELECT * FROM candidate WHERE institution = ? AND environment = ? AND id = ?",
            (candidate_id,),
        ).fetchone()
        if row is None:
            raise LifecycleBlocked("ML_CANDIDATE_NOT_FOUND")
        return row

    @staticmethod
    def manifest(row):
        if sha256(row["manifest"].encode()).hexdigest() != row["manifest_sha256"]:
            raise LifecycleBlocked("ML_CANDIDATE_MANIFEST_DRIFT")
        return CandidateManifest.model_validate_json(row["manifest"])

    def summary(self, conn, row):
        model = self.manifest(row)
        events = self.events(conn, row["id"])
        if not events:
            raise LifecycleBlocked("ML_CANDIDATE_HISTORY_MISSING")
        evaluations = [event["evaluation"] for event in events if event.get("evaluation")]
        axis_c = next((item for item in reversed(evaluations) if item["axis"] == "C"), None)
        latest = events[-1]
        active = self.active(conn, row["scope"])
        is_active = bool(active and active["candidate_id"] == row["id"])
        state = "SUPERSEDED" if latest["state"] == "ACTIVE" and not is_active else latest["state"]
        return {
            **model.model_dump(
                mode="json", exclude={"artifact", "dataset", "training_report", "blockers"}
            ),
            "id": row["id"],
            "state": state,
            "revision": latest["revision"],
            "created_at": row["created_at"],
            "artifact_sha256": model.artifact.sha256,
            "dataset_sha256": model.dataset.sha256,
            "training_report_sha256": model.training_report.sha256,
            "blockers": list(
                dict.fromkeys(
                    [
                        *model.blockers,
                        *(
                            ["INDEPENDENT_SCIENTIFIC_EVALUATION_REQUIRED"]
                            if model.evidence_kind == "real"
                            and (axis_c is None or axis_c["split_audit"] != "passed")
                            else []
                        ),
                    ]
                )
            ),
            "result_id": next(
                (item["result_id"] for item in reversed(evaluations) if item["result_id"]), None
            ),
            "active": is_active,
            "events": events,
            "evaluations": evaluations,
        }

    def request_event(self, conn, candidate_id, request_id, request_digest):
        row = self.execute(
            conn,
            """SELECT request_digest,event_data FROM candidate_event WHERE institution = ? AND environment = ?
                     AND candidate_id = ? AND request_id = ?""",
            (candidate_id, request_id),
        ).fetchone()
        if row and row["request_digest"] != request_digest:
            raise LifecycleBlocked("ML_IDEMPOTENCY_REQUEST_CONFLICT")
        return json.loads(row["event_data"]) if row else None

    def append(self, conn, candidate_id, *, request_id, request_digest, event):
        event["id"] = digest([self.environment, candidate_id, event["revision"], request_digest])
        event["candidate_id"] = candidate_id
        event["environment"] = self.environment
        event["at"] = _timestamp()
        self.execute(
            conn,
            "INSERT INTO candidate_event VALUES (?,?,?,?,?,?,?,?)",
            (
                candidate_id,
                event["revision"],
                request_id,
                request_digest,
                event["state"],
                _json(event),
            ),
        )
        return event

    def active(self, conn, slot):
        row = self.execute(
            conn,
            """SELECT event_data FROM deployment WHERE institution = ? AND environment = ?
                     AND slot = ? ORDER BY slot_revision DESC LIMIT 1""",
            (slot,),
        ).fetchone()
        return json.loads(row["event_data"]) if row else None

    def deployment(self, conn, deploy_id):
        row = self.execute(
            conn,
            "SELECT event_data FROM deployment WHERE institution = ? AND environment = ? AND id = ?",
            (deploy_id,),
        ).fetchone()
        if row is None:
            raise LifecycleBlocked("ML_DEPLOYMENT_NOT_FOUND")
        return json.loads(row["event_data"])

    def previous_activation(self, conn, slot, candidate_id):
        return self.execute(
            conn,
            """SELECT id FROM deployment WHERE institution = ? AND environment = ?
                     AND slot = ? AND candidate_id = ? LIMIT 1""",
            (slot, candidate_id),
        ).fetchone()

    def add_deployment(self, conn, slot, event):
        self.execute(
            conn,
            "INSERT INTO deployment VALUES (?,?,?,?,?,?,?)",
            (slot, event["slot_revision"], event["id"], event["candidate_id"], _json(event)),
        )

    def register(self, model, manifest_pin, *, authority):
        body = model.model_dump(mode="json")
        fingerprint = digest(body)
        # Model/version is immutable within one authority and environment.
        candidate_id = "c-" + digest([model.model_id, model.version])[:62]
        slot = digest(
            [
                model.model_id,
                model.sensor,
                model.year,
                model.region_scope,
                model.taxonomy_id,
                model.taxonomy_version,
                model.feature_signature,
            ]
        )
        with self.transaction(write=True) as conn:
            self.execute(
                conn,
                """INSERT INTO candidate VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(institution, environment, id) DO NOTHING""",
                (
                    candidate_id,
                    model.model_id,
                    model.version,
                    slot,
                    model.sensor,
                    model.year,
                    int("banten" in model.region_scope),
                    int("west-java" in model.region_scope),
                    fingerprint,
                    _json(body),
                    _timestamp(),
                ),
            )
            row = self.row(conn, candidate_id)
            if fingerprint != row["manifest_sha256"]:
                raise LifecycleBlocked("ML_CANDIDATE_VERSION_CONFLICT")
            if not self.events(conn, candidate_id):
                self.append(
                    conn,
                    candidate_id,
                    request_id="registration",
                    request_digest=fingerprint,
                    event={
                        "state": "CANDIDATE",
                        "previous_state": None,
                        "action": "register",
                        "revision": 1,
                        "authority": authority,
                        "actor_role": "registrar",
                        "reason": "candidate_manifest_pinned",
                        "evidence_sha256": manifest_pin.sha256,
                        "evidence_kind": model.evidence_kind,
                        "model_version": model.version,
                    },
                )
            return self.summary(conn, row)


class PostgresLifecycleStore(LifecycleStore):
    storage = "postgresql"

    def __init__(self, dsn, environment, institution):
        self.repository = LineageStore(dsn)
        self.environment = environment
        self.institution = institution

    @contextmanager
    def transaction(self, *, write=False):
        with self.repository.transaction(self.institution) as transaction:
            conn = transaction.connection
            conn.execute("SET LOCAL search_path TO sdss_mlops, pg_catalog")
            lock = "pg_advisory_xact_lock" if write else "pg_advisory_xact_lock_shared"
            conn.execute(
                f"SELECT {lock}(hashtext(%s), hashtext(%s))",
                ("sdss-mlops/" + self.institution, self.environment),
            )
            yield conn

    def execute(self, conn, sql, values=()):
        return super().execute(conn, sql.replace("?", "%s"), values)
