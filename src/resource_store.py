"""
JUSTICE-RX: Court Resource Register
====================================
SQLite-backed store for court-scoped resources: courtrooms, staff,
hearing sessions, weekly availability, bookings, and blocked periods.
"""

import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = PROJECT_ROOT / "data" / "local" / "justice_rx.sqlite3"


@contextmanager
def _connect(db_path=DEFAULT_DB):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        with conn:
            _ensure_tables(conn)
            yield conn


def _ensure_tables(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS court_resources (
            id INTEGER PRIMARY KEY,
            state_code INTEGER NOT NULL,
            dist_code INTEGER NOT NULL,
            court_no INTEGER NOT NULL,
            resource_type TEXT NOT NULL,       -- 'courtroom', 'staff', 'session'
            resource_name TEXT NOT NULL,
            description TEXT,
            is_active INTEGER DEFAULT 1,
            created_at TEXT,
            UNIQUE(state_code, dist_code, court_no, resource_type, resource_name)
        );

        CREATE TABLE IF NOT EXISTS weekly_availability (
            id INTEGER PRIMARY KEY,
            resource_id INTEGER NOT NULL REFERENCES court_resources(id),
            day_of_week INTEGER NOT NULL,       -- 0=Mon, 6=Sun
            start_time TEXT NOT NULL,            -- HH:MM
            end_time TEXT NOT NULL,              -- HH:MM
            UNIQUE(resource_id, day_of_week, start_time)
        );

        CREATE TABLE IF NOT EXISTS resource_bookings (
            id INTEGER PRIMARY KEY,
            resource_id INTEGER NOT NULL REFERENCES court_resources(id),
            case_id INTEGER,
            booking_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            task_type TEXT,                      -- 'scrutiny', 'hearing', etc.
            status TEXT DEFAULT 'confirmed',     -- 'confirmed', 'cancelled'
            notes TEXT,
            created_at TEXT,
            version INTEGER DEFAULT 1,
            UNIQUE(resource_id, booking_date, start_time, status)
        );

        CREATE TABLE IF NOT EXISTS blocked_periods (
            id INTEGER PRIMARY KEY,
            state_code INTEGER NOT NULL,
            dist_code INTEGER NOT NULL,
            court_no INTEGER NOT NULL,
            resource_id INTEGER REFERENCES court_resources(id),  -- NULL = all resources
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            reason TEXT,
            created_at TEXT
        );
    """)


# ── Resource CRUD ──────────────────────────────────────────

def add_resource(
    state_code, dist_code, court_no, *,
    resource_type: str, resource_name: str,
    description: str = "", db_path=DEFAULT_DB
) -> int:
    with _connect(db_path) as conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO court_resources
               (state_code, dist_code, court_no, resource_type, resource_name,
                description, created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (int(state_code), int(dist_code), int(court_no),
             resource_type, resource_name.strip(), description,
             datetime.now().isoformat()),
        )
        if cur.rowcount == 0:
            row = conn.execute(
                """SELECT id FROM court_resources
                   WHERE state_code=? AND dist_code=? AND court_no=?
                   AND resource_type=? AND resource_name=?""",
                (int(state_code), int(dist_code), int(court_no),
                 resource_type, resource_name.strip()),
            ).fetchone()
            if row:
                conn.execute("UPDATE court_resources SET is_active=1 WHERE id=?", (row["id"],))
                return row["id"]
            return -1
        return cur.lastrowid


def list_resources(state_code, dist_code, court_no, *,
                   resource_type: str | None = None,
                   db_path=DEFAULT_DB) -> list[dict]:
    with _connect(db_path) as conn:
        sql = """SELECT * FROM court_resources
                 WHERE state_code=? AND dist_code=? AND court_no=? AND is_active=1"""
        params: list = [int(state_code), int(dist_code), int(court_no)]
        if resource_type:
            sql += " AND resource_type=?"
            params.append(resource_type)
        sql += " ORDER BY resource_type, resource_name"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def remove_resource(resource_id: int, *, db_path=DEFAULT_DB):
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        bookings = _upcoming(conn, resource_id)
        if bookings:
            raise ValueError(_conflict_message(bookings[0]))
        conn.execute("UPDATE court_resources SET is_active=0 WHERE id=?",
                      (resource_id,))


# ── Weekly Availability ────────────────────────────────────

def set_availability(resource_id: int, day_of_week: int,
                     start_time: str, end_time: str, *,
                     db_path=DEFAULT_DB) -> int:
    with _connect(db_path) as conn:
        cur = conn.execute(
            """INSERT OR REPLACE INTO weekly_availability
               (resource_id, day_of_week, start_time, end_time)
               VALUES (?,?,?,?)""",
            (resource_id, day_of_week, start_time, end_time),
        )
        return cur.lastrowid


def get_availability(resource_id: int, *, db_path=DEFAULT_DB) -> list[dict]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """SELECT * FROM weekly_availability
               WHERE resource_id=? ORDER BY day_of_week, start_time""",
            (resource_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_court_availability(state_code, dist_code, court_no, *,
                           db_path=DEFAULT_DB) -> list[dict]:
    """All weekly availability entries for all resources at a court."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            """SELECT wa.*, cr.resource_name, cr.resource_type
               FROM weekly_availability wa
               JOIN court_resources cr ON wa.resource_id = cr.id
               WHERE cr.state_code=? AND cr.dist_code=? AND cr.court_no=?
               AND cr.is_active=1
               ORDER BY wa.day_of_week, wa.start_time""",
            (int(state_code), int(dist_code), int(court_no)),
        ).fetchall()
    return [dict(r) for r in rows]


def replace_availability(resource_id, entries, *, db_path=DEFAULT_DB):
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        for day, start, end in entries:
            if not (0 <= day <= 6 and start < end and
                    all(time.fromisoformat(t).strftime("%H:%M") == t for t in (start, end))):
                raise ValueError("Use working hours in HH:MM format with start before end.")
        for b in _upcoming(conn, resource_id):
            weekday = date.fromisoformat(b["booking_date"]).weekday()
            if not any(day == weekday and start <= b["start_time"] and end >= b["end_time"]
                       for day, start, end in entries):
                raise ValueError(_conflict_message(b))
        conn.execute("DELETE FROM weekly_availability WHERE resource_id=?", (resource_id,))
        conn.executemany(
            """INSERT INTO weekly_availability
               (resource_id, day_of_week, start_time, end_time) VALUES (?,?,?,?)""",
            [(resource_id, day, start, end) for day, start, end in entries],
        )


def clear_availability(resource_id: int, *, db_path=DEFAULT_DB):
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM weekly_availability WHERE resource_id=?",
                      (resource_id,))


# ── Bookings ───────────────────────────────────────────────

def _booking_available(conn, resource_id, booking_date, start_time, end_time):
    return conn.execute(
        """SELECT 1 FROM court_resources r
           WHERE r.id=? AND r.is_active=1 AND ? < ?
           AND NOT EXISTS (
               SELECT 1 FROM resource_bookings b
               WHERE b.resource_id=r.id AND b.booking_date=? AND b.status='confirmed'
                 AND b.start_time < ? AND b.end_time > ?
           )
           AND NOT EXISTS (
               SELECT 1 FROM blocked_periods p
               WHERE (p.state_code,p.dist_code,p.court_no)=(r.state_code,r.dist_code,r.court_no)
                 AND (p.resource_id=r.id OR p.resource_id IS NULL)
                 AND p.start_date <= ? AND p.end_date >= ?
           )""",
        (resource_id, start_time, end_time, booking_date, end_time, start_time,
         booking_date, booking_date),
    ).fetchone() is not None


def approve_case_booking(case_id, task_type, expected_stage, resource_ids, resource_types,
                         booking_date, start_time, end_time, *, db_path=DEFAULT_DB):
    """Reserve all resources and update the case in a single transaction."""
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        case = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
        if case is None or case["stage"] != expected_stage:
            return False
        weekday = date.fromisoformat(booking_date).weekday()
        court = tuple(case[field] for field in ("state_code", "dist_code", "court_no"))
        for rid, kind in zip(resource_ids, resource_types, strict=True):
            roster = conn.execute(
                """SELECT 1 FROM court_resources r JOIN weekly_availability a
                   ON a.resource_id=r.id WHERE r.id=? AND r.resource_type=?
                   AND (r.state_code,r.dist_code,r.court_no)=(?,?,?)
                   AND a.day_of_week=? AND a.start_time<=? AND a.end_time>=?""",
                (rid, kind, *court, weekday, start_time, end_time),
            ).fetchone()
            if not roster or not _booking_available(conn, rid, booking_date, start_time, end_time):
                return False
        conn.executemany(
            """INSERT INTO resource_bookings
               (resource_id,case_id,booking_date,start_time,end_time,task_type,created_at)
               VALUES (?,?,?,?,?,?,?)""",
            [(rid, case_id, booking_date, start_time, end_time, task_type,
              datetime.now().isoformat()) for rid in resource_ids],
        )
        conn.execute("UPDATE cases SET stage=? WHERE id=?", (task_type + "_scheduled", case_id))
        return True


def complete_case_booking(case_id, task_type, next_stage, *, db_path=DEFAULT_DB):
    with _connect(db_path) as conn:
        cursor = conn.execute(
            """UPDATE cases SET stage=?, ready_at=? WHERE id=? AND stage=? AND EXISTS (
               SELECT 1 FROM resource_bookings WHERE case_id=? AND task_type=?
               AND status='confirmed' AND booking_date || 'T' || end_time <= ?
            )""",
            (next_stage, datetime.now().isoformat(), case_id, task_type + "_scheduled", case_id, task_type,
             datetime.now().isoformat(timespec="minutes")),
        )
        return cursor.rowcount == 1


def create_booking(
    resource_id: int, booking_date: str,
    start_time: str, end_time: str, *,
    case_id: int | None = None,
    task_type: str = "hearing",
    notes: str = "",
    db_path=DEFAULT_DB,
) -> int | None:
    """
    Create a booking. Returns booking ID or None if slot is taken.
    Serializes availability checks and booking writes.
    """
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not _booking_available(conn, resource_id, booking_date, start_time, end_time):
            return None
        cur = conn.execute(
            """INSERT INTO resource_bookings
               (resource_id, case_id, booking_date, start_time, end_time,
                task_type, status, notes, created_at)
               VALUES (?,?,?,?,?,?,'confirmed',?,?)""",
            (resource_id, case_id, booking_date, start_time, end_time,
             task_type, notes, datetime.now().isoformat()),
        )
        return cur.lastrowid


def cancel_booking(booking_id: int, *, db_path=DEFAULT_DB):
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE resource_bookings SET status='cancelled' WHERE id=?",
            (booking_id,),
        )


def list_bookings(state_code, dist_code, court_no, *,
                  from_date: str | None = None,
                  to_date: str | None = None,
                  db_path=DEFAULT_DB) -> list[dict]:
    with _connect(db_path) as conn:
        sql = """SELECT rb.*, cr.resource_name, cr.resource_type
                 FROM resource_bookings rb
                 JOIN court_resources cr ON rb.resource_id = cr.id
                 WHERE cr.state_code=? AND cr.dist_code=? AND cr.court_no=?
                 AND rb.status='confirmed'"""
        params: list = [int(state_code), int(dist_code), int(court_no)]
        if from_date:
            sql += " AND rb.booking_date >= ?"
            params.append(from_date)
        if to_date:
            sql += " AND rb.booking_date <= ?"
            params.append(to_date)
        sql += " ORDER BY rb.booking_date, rb.start_time"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_booked_slots(resource_id: int, booking_date: str, *,
                     db_path=DEFAULT_DB) -> list[dict]:
    """Return confirmed bookings for a resource on a specific date."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            """SELECT * FROM resource_bookings
               WHERE resource_id=? AND booking_date=? AND status='confirmed'
               ORDER BY start_time""",
            (resource_id, booking_date),
        ).fetchall()
    return [dict(r) for r in rows]


# ── Blocked Periods ────────────────────────────────────────

def add_blocked_period(
    state_code, dist_code, court_no, *,
    start_date: str, end_date: str,
    reason: str = "",
    resource_id: int | None = None,
    db_path=DEFAULT_DB,
) -> int:
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if start_date > end_date:
            raise ValueError("The end date must be on or after the start date.")
        conflict = conn.execute("""SELECT b.*,r.resource_name FROM resource_bookings b
            JOIN court_resources r ON r.id=b.resource_id WHERE
            (r.state_code,r.dist_code,r.court_no)=(?,?,?) AND (? IS NULL OR r.id=?)
            AND b.status='confirmed' AND b.booking_date BETWEEN ? AND ?
            AND b.booking_date || 'T' || b.end_time > ? LIMIT 1""",
            (int(state_code), int(dist_code), int(court_no), resource_id, resource_id,
             start_date, end_date, datetime.now().isoformat(timespec="minutes"))).fetchone()
        if conflict:
            raise ValueError(_conflict_message(conflict))
        cur = conn.execute(
            """INSERT INTO blocked_periods
               (state_code, dist_code, court_no, resource_id,
                start_date, end_date, reason, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (int(state_code), int(dist_code), int(court_no),
             resource_id, start_date, end_date, reason,
             datetime.now().isoformat()),
        )
        return cur.lastrowid


def list_blocked_periods(state_code, dist_code, court_no, *,
                         db_path=DEFAULT_DB) -> list[dict]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """SELECT * FROM blocked_periods
               WHERE state_code=? AND dist_code=? AND court_no=?
               ORDER BY start_date""",
            (int(state_code), int(dist_code), int(court_no)),
        ).fetchall()
    return [dict(r) for r in rows]


def remove_blocked_period(period_id: int, *, db_path=DEFAULT_DB):
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM blocked_periods WHERE id=?", (period_id,))


# ── Utility ────────────────────────────────────────────────

def has_resources_configured(state_code, dist_code, court_no, *,
                             db_path=DEFAULT_DB) -> bool:
    """True if the court has at least one active resource."""
    resources = list_resources(state_code, dist_code, court_no, db_path=db_path)
    return len(resources) > 0


def weekly_capacity_summary(state_code, dist_code, court_no, *,
                            week_start: str | None = None,
                            db_path=DEFAULT_DB) -> dict:
    """
    Summarize this week's capacity: total slots, booked, available.
    week_start is a YYYY-MM-DD string for Monday of the target week.
    """
    if week_start is None:
        today = date.today()
        monday = today - timedelta(days=today.weekday())
        week_start = monday.isoformat()

    ws = date.fromisoformat(week_start)
    week_end = (ws + timedelta(days=6)).isoformat()

    resources = list_resources(state_code, dist_code, court_no, db_path=db_path)
    avail = get_court_availability(state_code, dist_code, court_no, db_path=db_path)
    bookings = list_bookings(state_code, dist_code, court_no,
                             from_date=week_start, to_date=week_end,
                             db_path=db_path)

    total_session_slots = len(avail) * 1  # each availability = 1 slot
    booked_count = len(bookings)

    return {
        "week_start": week_start,
        "week_end": week_end,
        "total_resources": len(resources),
        "courtrooms": len([r for r in resources if r["resource_type"] == "courtroom"]),
        "staff": len([r for r in resources if r["resource_type"] == "staff"]),
        "sessions": len([r for r in resources if r["resource_type"] == "session"]),
        "weekly_slots": total_session_slots,
        "booked_slots": booked_count,
        "available_slots": max(0, total_session_slots - booked_count),
    }

RESOURCE_LABELS = {"staff": "Registry clerk", "courtroom": "Courtroom", "session": "Hearing session"}
DEFAULT_WINDOWS = {"staff": ("09:00", "13:00"), "courtroom": ("10:00", "12:00"), "session": ("11:00", "13:00")}


def _upcoming(conn, resource_id):
    return conn.execute("""SELECT b.*, r.resource_name FROM resource_bookings b
        JOIN court_resources r ON r.id=b.resource_id WHERE b.resource_id=? AND b.status='confirmed'
        AND b.booking_date || 'T' || b.end_time > ? ORDER BY b.booking_date,b.start_time""",
        (resource_id, datetime.now().isoformat(timespec="minutes"))).fetchall()


def _conflict_message(b):
    return (f'{b["resource_name"]} has a confirmed booking on {b["booking_date"]} '
            f'at {b["start_time"]} for case {b["case_id"] or "unassigned"}.')


def set_resource_counts(state_code, dist_code, court_no, counts, *, db_path=DEFAULT_DB,
                        expected_counts=None, protect_bookings=True):
    court = (int(state_code), int(dist_code), int(court_no))
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if expected_counts is not None:
            active_counts = dict(conn.execute("""SELECT resource_type,count(*) FROM court_resources
                WHERE (state_code,dist_code,court_no)=(?,?,?) AND is_active=1 GROUP BY resource_type""", court))
            if any(active_counts.get(kind, 0) != value for kind, value in expected_counts.items()):
                raise ValueError("Court capacity changed. Use the current quantities and try again.")
        for kind, target in counts.items():
            if kind not in RESOURCE_LABELS or type(target) is not int or target < 0:
                raise ValueError("Enter a non-negative whole number for each resource.")
            rows = conn.execute("""SELECT * FROM court_resources WHERE
                (state_code,dist_code,court_no,resource_type)=(?,?,?,?) ORDER BY id""", (*court, kind)).fetchall()
            active = [r for r in rows if r["is_active"]]
            excess = len(active) - target
            conflicts = []
            for r in reversed(active):
                if excess <= 0:
                    break
                bookings = _upcoming(conn, r["id"]) if protect_bookings else ()
                if bookings:
                    conflicts.append(_conflict_message(bookings[0]))
                    continue
                conn.execute("UPDATE court_resources SET is_active=0 WHERE id=?", (r["id"],))
                excess -= 1
            if excess > 0:
                raise ValueError(" ".join(conflicts))
            needed = target - len(active)
            for r in rows:
                if needed <= 0:
                    break
                if not r["is_active"]:
                    conn.execute("UPDATE court_resources SET is_active=1 WHERE id=?", (r["id"],))
                    needed -= 1
            existing_names = {r["resource_name"] for r in rows}
            serial = 1
            for _ in range(needed):
                name = f"{RESOURCE_LABELS[kind]} {serial}"
                while name in existing_names:
                    serial += 1
                    name = f"{RESOURCE_LABELS[kind]} {serial}"
                rid = conn.execute("""INSERT INTO court_resources
                    (state_code, dist_code, court_no, resource_type, resource_name, created_at)
                    VALUES (?,?,?,?,?,?)""", (*court, kind, name, datetime.now().isoformat())).lastrowid
                existing_names.add(name)
                hours = (conn.execute("SELECT day_of_week,start_time,end_time FROM weekly_availability WHERE resource_id=?",
                                      (active[0]["id"],)).fetchall() if active else
                         [(weekday, *DEFAULT_WINDOWS[kind]) for weekday in range(5)])
                conn.executemany("INSERT INTO weekly_availability(resource_id,day_of_week,start_time,end_time) VALUES (?,?,?,?)",
                                 [(rid, *window) for window in hours])


def close_case(case_id, *, db_path=DEFAULT_DB, now=None):
    """Record disposal and release remaining reservations atomically at minute precision."""
    now = now or datetime.now()
    day, clock = now.date().isoformat(), now.strftime("%H:%M")
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        changed = conn.execute("""UPDATE cases SET stage='disposed', completed_at=?
            WHERE id=? AND stage NOT IN ('disposed','transferred')""", (now.isoformat(), case_id))
        if not changed.rowcount:
            return False
        conn.execute("""UPDATE resource_bookings SET status='released-' || id WHERE case_id=?
            AND status='confirmed' AND (booking_date>? OR (booking_date=? AND start_time>=?))""",
            (case_id, day, day, clock))
        conn.execute("""UPDATE resource_bookings SET notes=coalesce(notes,'') || ' Originally booked until ' || end_time,
            end_time=? WHERE case_id=? AND status='confirmed' AND booking_date=? AND start_time<? AND end_time>?""",
            (clock, case_id, day, clock, clock))
        return True


def case_booking_history(case_id, *, db_path=DEFAULT_DB):
    with _connect(db_path) as conn:
        return [dict(r) for r in conn.execute("""SELECT r.resource_name,b.booking_date,b.start_time,b.end_time,
            CASE WHEN b.status LIKE 'released-%' THEN 'released' ELSE b.status END AS status, b.notes, b.task_type
            FROM resource_bookings b JOIN court_resources r ON r.id=b.resource_id
            WHERE b.case_id=? ORDER BY b.booking_date,b.start_time""", (case_id,))]


def reset_demo_courts(*, db_path=DEFAULT_DB):
    """Clear both Pune demo workspaces and restore their weekday rosters atomically."""
    scope = "state_code=1 AND dist_code=25 AND court_no IN (1,2)"
    resource_ids = f"SELECT id FROM court_resources WHERE {scope}"
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"DELETE FROM resource_bookings WHERE resource_id IN ({resource_ids})")
        conn.execute(f"DELETE FROM weekly_availability WHERE resource_id IN ({resource_ids})")
        conn.execute(f"DELETE FROM blocked_periods WHERE {scope}")
        conn.execute(f"DELETE FROM court_resources WHERE {scope}")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cases'").fetchone():
            conn.execute(f"DELETE FROM cases WHERE {scope}")
        names = {"staff": "Demo Registry Clerk", "courtroom": "Demo Courtroom",
                 "session": "Demo Civil Hearing Session"}
        for court in (1, 2):
            for kind, name in names.items():
                rid = conn.execute("""INSERT INTO court_resources
                    (state_code,dist_code,court_no,resource_type,resource_name,description,created_at)
                    VALUES (1,25,?,?,?,?,?)""", (court, kind, name, "Fictional roster for project demonstration",
                                                datetime.now().isoformat())).lastrowid
                conn.executemany("""INSERT INTO weekly_availability
                    (resource_id,day_of_week,start_time,end_time) VALUES (?,?,?,?)""",
                    [(rid, day, *DEFAULT_WINDOWS[kind]) for day in range(5)])


def reschedule_case_task(case_id, task_type, old_date, old_start, new_date, new_start, *, db_path=DEFAULT_DB):
    """Atomically move every resource for a scheduled task, or leave all unchanged."""
    try:
        old = datetime.fromisoformat(f"{old_date}T{old_start}")
        new = datetime.fromisoformat(f"{new_date}T{new_start}")
        if old <= datetime.now() or new <= datetime.now():
            return False, "Only future reservations can be moved."
    except (ValueError, TypeError):
        return False, "Invalid date or time."
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        case = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
        if not case or task_type not in ("hearing","scrutiny") or case["stage"] != task_type+"_scheduled":
            return False, "Case stage changed; refresh the calendar."
        rows = conn.execute("""SELECT b.*, r.resource_type FROM resource_bookings b
            JOIN court_resources r ON r.id=b.resource_id
            WHERE b.case_id=? AND b.task_type=? AND b.booking_date=? AND b.start_time=? AND b.status='confirmed'""",
            (case_id,task_type,old_date,old_start)).fetchall()
        required = ["courtroom","session"] if task_type=="hearing" else ["staff"]
        if sorted(r["resource_type"] for r in rows) != sorted(required):
            return False, "Reservation changed; refresh the calendar."
        if old == new:
            return True, "Slot unchanged."
        conn.execute("SAVEPOINT move_task")
        for row in rows:
            conn.execute("UPDATE resource_bookings SET status='rescheduled-' || id WHERE id=?", (row["id"],))
        for row in rows:
            end = new + (datetime.fromisoformat(f"{old_date}T{row['end_time']}")-old)
            end_time = end.strftime("%H:%M")
            start_time = new.strftime("%H:%M")
            day = new.date().isoformat()
            roster = conn.execute("""SELECT 1 FROM weekly_availability WHERE resource_id=?
                AND day_of_week=? AND start_time<=? AND end_time>=?""",
                (row["resource_id"],new.weekday(),start_time,end_time)).fetchone()
            if end.date()!=new.date() or not roster or not _booking_available(conn,row["resource_id"],day,start_time,end_time):
                conn.execute("ROLLBACK TO move_task")
                conn.execute("RELEASE move_task")
                return False, "Conflict: resource unavailable, blocked or already booked. Original booking retained."
            conn.execute("""INSERT INTO resource_bookings(resource_id,case_id,booking_date,start_time,end_time,task_type,notes,created_at)
                VALUES (?,?,?,?,?,?,?,?)""",(row["resource_id"],case_id,day,start_time,end_time,task_type,
                f"Rescheduled from {old_date} {old_start}",datetime.now().isoformat()))
        conn.execute("RELEASE move_task")
        return True, "All task resources rescheduled successfully."
