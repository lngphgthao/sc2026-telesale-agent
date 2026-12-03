"""Shared gap rules and explicit SQLite storage for isolated local experiments."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
import hashlib
import json
import os
from vectoriis.paths import REPO_ROOT
from pathlib import Path
import re
import sqlite3
import uuid
import unicodedata

ROOT = REPO_ROOT
TOPICS = {"returns", "warranty", "delivery", "promotions", "faq", "spec_appliance", "spec_fashion", "holiday"}
RESTRICTED = re.compile(r"y tế|chữa bệnh|điều trị|chẩn đoán|giá (?:sàn|nhập|vốn)|nhà cung cấp|nội bộ|supplier|wholesale cost", re.I)


# Who fixes a gap. Only "knowledge" gaps can be closed by a reviewed supplement; the others are a
# planner/tool-gate defect, an infrastructure failure, or a topic (price, stock, orders) that tools own.
TRACKS = ("knowledge", "planner", "engineering", "out_of_scope")

# A review must name the person. Shared or tool identities cannot carry an approval.
_PLACEHOLDER_REVIEWERS = re.compile(
    r"^(?:workspace|staff|admin|reviewer|assistant|ai|bot|claude|gpt|llm|system|detector|regression|test|unknown)$", re.I)
REVIEWER_KINDS = {"staff", "cli"}


def track(kind, topic):
    if kind == "lookup_missing":
        return "planner"
    if kind == "technical_error":
        return "engineering"
    if topic not in TOPICS:
        return "out_of_scope"
    return "knowledge"


def check_reviewer(reviewer, reviewer_kind):
    """``staff``: the signed-in account the web proxy forwards (``staff:<username>``).
    ``cli``: a name typed on the command line; reports count it as unverified, not as a staff review."""
    reviewer = (reviewer or "").strip()
    if reviewer_kind not in REVIEWER_KINDS:
        raise ValueError("Reviewer kind must be staff or cli")
    name = reviewer.split(":", 1)[1] if reviewer_kind == "staff" and reviewer.startswith("staff:") else reviewer
    if reviewer_kind == "staff" and not reviewer.startswith("staff:"):
        raise ValueError("A staff review must come from a signed-in staff account")
    if reviewer_kind == "cli" and reviewer.lower().startswith("staff:"):
        raise ValueError("Only the signed-in web review may record a staff account")
    if not name.strip() or _PLACEHOLDER_REVIEWERS.match(name.strip()):
        raise ValueError("The reviewer must be a named person, not a shared or tool identity")
    return reviewer


def words(text):
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return set(re.findall(r"[a-z0-9]+", "".join(c for c in text if not unicodedata.combining(c))))


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class GapStore:
    def __new__(cls, directory=None, policy_path=None, **kwargs):
        if cls is GapStore and directory is None:
            backend = os.getenv("KNOWLEDGE_GAP_BACKEND", "postgres").lower()
            if backend == "postgres":
                from .postgres_store import PostgresGapStore
                return object.__new__(PostgresGapStore)
            if backend != "sqlite":
                raise ValueError("KNOWLEDGE_GAP_BACKEND must be postgres or sqlite")
        return object.__new__(cls)

    def __init__(self, directory: Path | None = None, policy_path: Path | None = None):
        location = Path(directory or os.getenv("KNOWLEDGE_GAP_DIR", str(ROOT / "runs/knowledge_gap")))
        self.root = (location if location.is_absolute() else ROOT / location).resolve()
        self.db = self.root / "gaps.sqlite3"
        self.policy_path = Path(policy_path or (self.root / "bo-sung.md" if directory else
                                os.getenv("KNOWLEDGE_GAP_POLICY_PATH") or ROOT / "reference/policy/bo-sung.md"))
        if not self.policy_path.is_absolute():
            self.policy_path = ROOT / self.policy_path

    def exists(self):
        return self.db.exists()

    def regression_case(self, gap_id):
        return json.loads((self.root / "regression" / f"{gap_id}.json").read_text(encoding="utf-8-sig"))

    def save_case(self, c, case):
        atomic_json(self.root / "regression" / f"{case['gap_id']}.json", case)

    @contextmanager
    def read(self):
        connection = sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self):
        self.root.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS gaps (
                    id TEXT PRIMARY KEY, fingerprint TEXT UNIQUE NOT NULL,
                    question TEXT NOT NULL, topic TEXT NOT NULL, kind TEXT NOT NULL,
                    status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    review TEXT);
                CREATE TABLE IF NOT EXISTS observations (
                    gap_id TEXT NOT NULL, session_ref TEXT NOT NULL, turn_ref TEXT NOT NULL,
                    payload TEXT NOT NULL, UNIQUE(gap_id, session_ref, turn_ref));
                CREATE TABLE IF NOT EXISTS feedback (
                    gap_id TEXT NOT NULL, source TEXT NOT NULL, ref TEXT NOT NULL,
                    payload TEXT NOT NULL, UNIQUE(gap_id, source, ref));
                CREATE TABLE IF NOT EXISTS history (
                    gap_id TEXT NOT NULL, at TEXT NOT NULL, actor TEXT NOT NULL,
                    action TEXT NOT NULL, old_value TEXT, new_value TEXT);
                CREATE VIRTUAL TABLE IF NOT EXISTS supplements USING fts5(
                    gap_id UNINDEXED, topic UNINDEXED, sku UNINDEXED,
                    question, answer, tokenize='unicode61 remove_diacritics 2');
            """)
            connection.execute("BEGIN IMMEDIATE")
            legacy = any(
                [column[0] for column in connection.execute("SELECT name FROM pragma_index_info(?) ORDER BY seqno", (index[1],))]
                == ["session_ref", "turn_ref"]
                for index in connection.execute("PRAGMA index_list(observations)") if index[2]
            )
            if legacy:
                connection.execute("ALTER TABLE observations RENAME TO observations_legacy")
                connection.execute("""CREATE TABLE observations (
                    gap_id TEXT NOT NULL, session_ref TEXT NOT NULL, turn_ref TEXT NOT NULL,
                    payload TEXT NOT NULL, UNIQUE(gap_id, session_ref, turn_ref))""")
                connection.execute("INSERT INTO observations SELECT * FROM observations_legacy")
                connection.execute("DROP TABLE observations_legacy")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def audit(c, gap_id, actor, action, old, new):
        c.execute("INSERT INTO history VALUES (?,?,?,?,?,?)", (
            gap_id, now(), actor, action, json.dumps(old, ensure_ascii=False), json.dumps(new, ensure_ascii=False)))

    def record(self, question, topic, kind, observation):
        namespace = topic
        if kind in {"lookup_missing", "technical_error"}:
            namespace += ":" + kind
        fingerprint = hashlib.sha256((namespace + "\n" + " ".join(question.casefold().split())).encode()).hexdigest()
        with self.transaction() as c:
            row = c.execute("SELECT id FROM gaps WHERE fingerprint=?", (fingerprint,)).fetchone()
            gap_id = row["id"] if row else "GAP-" + uuid.uuid4().hex[:12].upper()
            if not row:
                c.execute("INSERT INTO gaps VALUES (?,?,?,?,?,?,?,?,NULL)",
                          (gap_id, fingerprint, question, topic, kind, "open", now(), now()))
                self.audit(c, gap_id, "detector", "created", None, {"kind": kind, "question": question})
            c.execute("INSERT INTO observations VALUES (?,?,?,?) ON CONFLICT (gap_id,session_ref,turn_ref) DO NOTHING", (
                gap_id, observation["session_ref"], observation["turn_ref"], json.dumps(observation, ensure_ascii=False)))
        return gap_id

    def list(self, *, gap_id=None, include_details=True):
        if not self.exists():
            return []
        with self.read() as c:
            query = "SELECT * FROM gaps"
            params = ()
            if gap_id is not None:
                query += " WHERE id=?"
                params = (gap_id,)
            rows = [dict(row) for row in c.execute(query + " ORDER BY created_at", params)]
            for row in rows:
                row["review"] = json.loads(row["review"]) if row["review"] else None
                if not include_details:
                    row["observations"] = [{"source": x[0]} for x in c.execute(
                        "SELECT json_extract(payload, '$.source') FROM observations WHERE gap_id=?", (row["id"],))]
                    continue
                row["observations"] = [json.loads(x[0]) for x in c.execute("SELECT payload FROM observations WHERE gap_id=?", (row["id"],))]
                row["feedback"] = [dict(x) for x in c.execute("SELECT source,ref,payload FROM feedback WHERE gap_id=?", (row["id"],))]
                row["history"] = [dict(x) for x in c.execute("SELECT * FROM history WHERE gap_id=? ORDER BY at", (row["id"],))]
            return rows

    def review(self, gap_id, decision, reviewer, *, answer="", source="", checks=None,
               reason="", sku=None, valid_from=None, valid_to=None, expected_updated_at=None, reviewer_kind="cli"):
        if decision not in {"approve", "reject", "open"} or not (reviewer or "").strip():
            raise ValueError("A reviewer and approve/reject/open decision are required")
        reviewer = check_reviewer(reviewer, reviewer_kind)
        checks = checks or {}
        if not isinstance(checks, dict):
            raise ValueError("Checks must be an object")
        for values in (checks.get("required_patterns", []), checks.get("forbidden_patterns", [])):
            if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
                raise ValueError("Check patterns must be lists of nonempty strings")
            for pattern in values:
                try:
                    re.compile(pattern, re.I)
                except re.error as error:
                    raise ValueError("Invalid check regex: " + str(error)) from error
        if decision == "approve" and (not answer.strip() or not source.strip() or not checks.get("required_patterns")):
            raise ValueError("Approval requires answer, verified source and reviewer-supplied required_patterns")
        for value in (valid_from, valid_to):
            if value:
                date.fromisoformat(value)
        if valid_from and valid_to and valid_from > valid_to:
            raise ValueError("Invalid effective date range")
        with self.transaction() as c:
            row = c.execute("SELECT * FROM gaps WHERE id=?", (gap_id,)).fetchone()
            if not row:
                raise ValueError("Unknown gap ID")
            if expected_updated_at is not None and row["updated_at"] != expected_updated_at:
                raise ValueError("Gap changed. Reload before reviewing.")
            if decision == "approve" and (row["topic"] not in TOPICS or RESTRICTED.search(row["question"] + " " + answer)):
                raise ValueError("Only public, in-scope policy knowledge can be approved")
            if decision == "approve" and row["kind"] == "technical_error":
                raise ValueError("Infrastructure failures require a technical fix, not new policy knowledge")
            if decision == "approve" and row["kind"] == "lookup_missing":
                raise ValueError("A missing lookup must be investigated before publishing policy knowledge")
            from vectoriis.eval.trace_export import mask
            if decision == "approve" and mask(answer) != answer:
                raise ValueError("Public supplements must not contain personal information or secrets")
            review = {"reviewer": reviewer, "reviewer_kind": reviewer_kind, "at": now(), "answer": answer, "source": source,
                      "checks": checks, "reason": reason, "sku": sku, "valid_from": valid_from, "valid_to": valid_to}
            status = {"approve": "approved", "reject": "rejected", "open": "open"}[decision]
            self.audit(c, gap_id, reviewer, decision, dict(row), {"status": status, "review": review})
            c.execute("UPDATE gaps SET status=?,review=?,updated_at=? WHERE id=?",
                      (status, json.dumps(review, ensure_ascii=False), review["at"], gap_id))
            if row["status"] in {"applied", "verified"}:
                # A changed/reopened review withdraws the previous searchable version.
                c.execute("DELETE FROM supplements WHERE gap_id=?", (gap_id,))
                self.publish_document(c)
        return review["at"]

    def publish_document(self, c, include_id=None):
        published = c.execute("SELECT * FROM gaps WHERE status IN ('applied','verified') OR id=? ORDER BY id", (include_id,))
        document = ["# Bổ sung kiến thức công khai đã duyệt", ""]
        for item in published:
            r = json.loads(item["review"])
            document.extend([f"## [{item['id']}] {item['question']}",
                             f"Topic: {item['topic']}; SKU: {r['sku'] or '*'}", r["answer"],
                             f"Nguồn: {r['source']}; Duyệt: {r['reviewer']}; Lúc: {r['at']}", ""])
        atomic_text(self.policy_path, "\n".join(document))

    def apply(self, gap_id, *, expected_updated_at=None):
        with self.transaction() as c:
            row = c.execute("SELECT * FROM gaps WHERE id=?", (gap_id,)).fetchone()
            if not row or row["status"] not in {"approved", "applied", "verified"}:
                raise ValueError("Gap must be approved first")
            if expected_updated_at is not None and row["updated_at"] != expected_updated_at:
                raise ValueError("Gap changed. Reload before applying.")
            if row["topic"] not in TOPICS or row["kind"] in {"technical_error", "lookup_missing"}:
                raise ValueError("Only reviewed public knowledge gaps can be published")
            review = json.loads(row["review"])
            # Publish files first. A failed write rolls back the searchable index/state.
            self.publish_document(c, gap_id)
            case = {"gap_id": gap_id, "question": row["question"], "topic": row["topic"],
                    "sku": review["sku"], "source": review["source"],
                    "expected_answer": review["answer"], "checks": review["checks"],
                    "grader": "reviewer-supplied regex assertions; not a semantic correctness proof"}
            self.save_case(c, case)
            c.execute("DELETE FROM supplements WHERE gap_id=?", (gap_id,))
            c.execute("INSERT INTO supplements VALUES (?,?,?,?,?)", (gap_id, row["topic"], review["sku"], row["question"], review["answer"]))
            if row["status"] == "approved":
                c.execute("UPDATE gaps SET status='applied',updated_at=? WHERE id=?", (now(), gap_id))
                self.audit(c, gap_id, review["reviewer"], "applied", "approved", "applied")
        return case

    def search(self, question, topic, sku=None, on=None):
        if not question or not self.exists() or os.getenv("KNOWLEDGE_GAP_SUPPLEMENTS_ENABLED", "true").lower() != "true":
            return []
        terms = list(dict.fromkeys(re.findall(r"[^\W_]+", question.casefold())))
        if not terms:
            return []
        query = " OR ".join('"' + term + '"' for term in terms[:64])
        with self.read() as c:
            rows = c.execute("""SELECT s.gap_id,s.question,s.answer,g.review FROM supplements s JOIN gaps g ON g.id=s.gap_id
                WHERE supplements MATCH ? AND s.topic=? AND (s.sku IS NULL OR s.sku=?)
                AND g.status IN ('applied','verified') ORDER BY bm25(supplements) LIMIT 3""", (query, topic, sku)).fetchall()
        return self.match_sections(rows, question, on)

    def match_sections(self, rows, question, on=None):
        found = []
        effective = on or date.today().isoformat()
        for row in rows:
            review = json.loads(row["review"])
            if review["valid_from"] and effective < review["valid_from"] or review["valid_to"] and effective > review["valid_to"]:
                continue
            # Common question words alone must not pull an unrelated supplement.
            stop = words("cho tôi mình anh chị em hỏi có không là và thì được ạ của với như nào bao nhiêu sản phẩm")
            useful = {term for term in words(question) if term not in stop and len(term) > 1 or term.isdigit()}
            haystack = words(row["question"] + " " + row["answer"])
            # Query matching is conservative; ambiguous/weak matches are left unanswered.
            if (not useful or len(useful & haystack) / len(useful) < 0.6
                    or len(useful & haystack) < min(2, len(useful))
                    or any(term not in haystack for term in useful if any(c.isdigit() for c in term))):
                continue
            found.append({"id": row["gap_id"], "title": "Bổ sung đã duyệt", "text": row["answer"],
                          "source": "policy/bo-sung.md#" + row["gap_id"], "verified_source": review["source"],
                          "reviewed_by": review["reviewer"], "supplement": True})
        return found

    def feedback(self, gap_id, source, ref, payload):
        if source not in {"outcome", "evaluator"} or not ref:
            raise ValueError("Feedback requires outcome/evaluator and an evidence reference")
        with self.transaction() as c:
            if not c.execute("SELECT id FROM gaps WHERE id=?", (gap_id,)).fetchone():
                raise ValueError("Unknown gap ID")
            c.execute("INSERT INTO feedback VALUES (?,?,?,?) ON CONFLICT (gap_id,source,ref) DO UPDATE SET payload=excluded.payload", (gap_id, source, ref, json.dumps(payload, ensure_ascii=False)))

    def snapshot(self):
        if os.getenv("KNOWLEDGE_GAP_SUPPLEMENTS_ENABLED", "true").lower() != "true":
            return hashlib.sha256(b"disabled").hexdigest()
        rows = []
        if self.exists():
            with self.read() as c:
                rows = [dict(r) for r in c.execute("SELECT id,question,topic,review FROM gaps WHERE status IN ('applied','verified') ORDER BY id")]
        return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
