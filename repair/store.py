import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone


class WorkflowError(ValueError):
    pass


def required(value, label, limit):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise WorkflowError(f"请填写{label}（1–{limit} 字）。")
    return value.strip()


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path, operators):
        self.path = path
        self.operators = frozenset(operators)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tickets (
                    id INTEGER PRIMARY KEY,
                    form_id TEXT NOT NULL UNIQUE,
                    reporter TEXT NOT NULL,
                    location TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    assignee TEXT,
                    result TEXT,
                    created_at TEXT NOT NULL,
                    claimed_at TEXT,
                    completed_at TEXT,
                    group_message TEXT
                );
                CREATE TABLE IF NOT EXISTS deliveries (
                    id INTEGER PRIMARY KEY,
                    ticket_id INTEGER NOT NULL REFERENCES tickets(id),
                    kind TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    retry_at REAL NOT NULL DEFAULT 0,
                    last_error TEXT,
                    delivered INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS operator_overrides (
                    actor TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS roster_commands (
                    message_id TEXT PRIMARY KEY
                );
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=1)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def enqueue(db, ticket_id, kind):
        db.execute("INSERT INTO deliveries(ticket_id, kind) VALUES (?, ?)", (ticket_id, kind))

    def create(self, form_id, reporter, location, description):
        if not form_id or not reporter:
            raise WorkflowError("无法识别报修表单。")
        location = required(location, "地点", 100)
        description = required(description, "故障描述", 500)
        with self.connection() as db:
            insert = db.execute("""
                INSERT INTO tickets(form_id, reporter, location, description, created_at)
                VALUES (?, ?, ?, ?, ?) ON CONFLICT(form_id) DO NOTHING
            """, (form_id, reporter, location, description, timestamp()))
            if insert.rowcount:
                self.enqueue(db, insert.lastrowid, "receipt")
                self.enqueue(db, insert.lastrowid, "group")
            ticket = db.execute(
                "SELECT id, reporter FROM tickets WHERE form_id=?", (form_id,)
            ).fetchone()
            if ticket["reporter"] != reporter:
                raise WorkflowError("只能提交自己的报修表单。")
            return ticket["id"]

    def recent_for_reporter(self, reporter):
        with self.connection() as db:
            return db.execute("""
                SELECT id, location, status FROM tickets
                WHERE reporter=? ORDER BY id DESC LIMIT 5
            """, (reporter,)).fetchall()

    def set_operator(self, message_id, actor, enabled):
        with self.connection() as db:
            inserted = db.execute("INSERT OR IGNORE INTO roster_commands VALUES (?)", (message_id,))
            if inserted.rowcount:
                db.execute("""
                    INSERT INTO operator_overrides VALUES (?, ?)
                    ON CONFLICT(actor) DO UPDATE SET enabled=excluded.enabled
                """, (actor, enabled))

    def change(self, ticket_id, actor, message_id, result=None):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if result is None:
                override = db.execute(
                    "SELECT enabled FROM operator_overrides WHERE actor=?", (actor,)
                ).fetchone()
                allowed = override["enabled"] if override else actor in self.operators
                if not allowed:
                    raise WorkflowError("只有指定运维人员可以操作工单。")
                update = db.execute("""
                    UPDATE tickets SET status='active', assignee=?, claimed_at=?
                    WHERE id=? AND status='pending' AND group_message=?
                """, (actor, timestamp(), ticket_id, message_id))
                error = "工单已被认领或当前卡片不可用。"
            else:
                result = required(result, "处理结果", 500)
                update = db.execute("""
                    UPDATE tickets SET status='review', result=?, completed_at=?
                    WHERE id=? AND status='active' AND assignee=? AND group_message=?
                """, (result, timestamp(), ticket_id, actor, message_id))
                error = "只有当前处理人可以完成工单。"
            if not update.rowcount:
                raise WorkflowError(error)
            self.enqueue(db, ticket_id, "refresh")
            if result is not None:
                self.enqueue(db, ticket_id, "review")

    def review(self, ticket_id, actor, delivery_id, accepted):
        with self.connection() as db:
            update = db.execute("""
                UPDATE tickets SET status=?,
                    assignee=CASE WHEN ? THEN assignee END,
                    result=CASE WHEN ? THEN result END,
                    claimed_at=CASE WHEN ? THEN claimed_at END,
                    completed_at=CASE WHEN ? THEN completed_at END
                WHERE id=? AND reporter=? AND status='review'
                    AND ?=(SELECT MAX(id) FROM deliveries WHERE ticket_id=tickets.id AND kind='review')
            """, ("done" if accepted else "pending", accepted, accepted, accepted, accepted,
                  ticket_id, actor, delivery_id))
            if not update.rowcount:
                raise WorkflowError("只有报修人可以操作当前待验收的工单。")
            self.enqueue(db, ticket_id, "refresh")

    def next_delivery(self):
        with self.connection() as db:
            return db.execute("""
                SELECT d.id AS delivery_id, d.kind, d.attempts, t.*
                FROM deliveries d JOIN tickets t ON t.id=d.ticket_id
                WHERE d.delivered=0 AND d.retry_at<=? ORDER BY d.id LIMIT 1
            """, (time.time(),)).fetchone()

    def delivered(self, delivery, group_message=None):
        with self.connection() as db:
            if group_message:
                db.execute("UPDATE tickets SET group_message=? WHERE id=?", (group_message, delivery["id"]))
            db.execute(
                "UPDATE deliveries SET delivered=1, last_error=NULL WHERE id=?", (delivery["delivery_id"],)
            )

    def retry(self, delivery, error):
        delay = min(300, 2 ** min(delivery["attempts"] + 1, 9))
        with self.connection() as db:
            db.execute("""
                UPDATE deliveries SET attempts=attempts+1, retry_at=?, last_error=? WHERE id=?
            """, (time.time() + delay, str(error)[:500], delivery["delivery_id"]))
