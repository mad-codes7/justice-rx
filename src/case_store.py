"""Store and retrieve case filings for the selected court."""

import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = PROJECT_ROOT / "data" / "local" / "justice_rx.sqlite3"


@contextmanager
def _connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(path)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")

        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS cases (
                    id INTEGER PRIMARY KEY,
                    state_code INTEGER NOT NULL,
                    dist_code INTEGER NOT NULL,
                    court_no INTEGER NOT NULL,
                    filing_reference TEXT NOT NULL COLLATE NOCASE,
                    filing_date TEXT NOT NULL,
                    case_type TEXT NOT NULL,
                    UNIQUE (state_code, dist_code, court_no, filing_reference)
                )
            """)
            # Backward-compatible schema migrations
            _migrate(connection)
            yield connection


def _migrate(connection):
    """Add new columns if they do not exist yet (backward-compatible)."""
    existing = {
        row[1] for row in connection.execute("PRAGMA table_info(cases)").fetchall()
    }
    migrations = [
        ("cnr", "TEXT"),
        ("intake_reference", "TEXT"),
        ("source", "TEXT DEFAULT 'manual'"),
        ("stage", "TEXT DEFAULT 'registered'"),
        ("forecast_json", "TEXT"),
        ("forecast_generated_at", "TEXT"),
        ("forecast_model_version", "TEXT"),
        ("created_at", "TEXT"),
        ("completed_at", "TEXT"),
        ("ready_at", "TEXT"),
        ("document_pdf", "BLOB"),
    ]
    for col, typedef in migrations:
        if col not in existing:
            connection.execute(f"ALTER TABLE cases ADD COLUMN {col} {typedef}")


def _court_key(state_code, dist_code, court_no):
    if state_code is None or dist_code is None or court_no in (None, "__ALL__"):
        raise ValueError("Select a specific court to view or register cases.")

    return int(state_code), int(dist_code), int(court_no)


def _generate_intake_ref() -> str:
    """Generate a local intake reference when no CNR/filing-ref is provided."""
    short = uuid.uuid4().hex[:8].upper()
    return f"INT-{short}"


def register_case(
    state_code,
    dist_code,
    court_no,
    *,
    filing_reference: str,
    filing_date: date,
    case_type: str,
    cnr: str | None = None,
    source: str = "manual",
    forecast_json: str | None = None,
    model_version: str | None = None,
    document_pdf: bytes | None = None,
    db_path=DEFAULT_DB,
) -> int:
    """Save a filing and return its internal case ID."""
    if document_pdf is not None and (len(document_pdf) > 20*1024*1024 or not document_pdf.startswith(b"%PDF-")):
        raise ValueError("Invalid PDF or document exceeds 20 MB.")
    court = _court_key(state_code, dist_code, court_no)
    reference = filing_reference.strip()
    category = case_type.strip()

    if not reference:
        reference = _generate_intake_ref()

    if not category:
        raise ValueError("Enter a case type.")

    intake_ref = _generate_intake_ref() if source == "pdf_upload" else None

    now = datetime.now().isoformat()
    with _connect(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO cases
                (state_code, dist_code, court_no, filing_reference, filing_date,
                 case_type, cnr, intake_reference, source, stage, created_at,
                 forecast_json, forecast_generated_at, forecast_model_version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'registered', ?, ?, ?, ?)
            ON CONFLICT (state_code, dist_code, court_no, filing_reference)
            DO NOTHING
            """,
            (*court, reference, filing_date.isoformat(), category,
             cnr, intake_ref, source, now, forecast_json, now if forecast_json else None, model_version),
        )

        if cursor.rowcount == 0:
            raise ValueError("This filing reference already exists in the selected court.")

        if document_pdf is not None:
            connection.execute("UPDATE cases SET document_pdf=? WHERE id=?", (document_pdf,cursor.lastrowid))
        return cursor.lastrowid


def get_case(case_id: int, *, db_path=DEFAULT_DB) -> dict | None:
    """Return a single case by its internal ID."""
    with _connect(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM cases WHERE id = ?", (case_id,)
        ).fetchone()
    return dict(row) if row else None


def update_case_forecast(
    case_id: int,
    *,
    forecast_json: str,
    model_version: str,
    db_path=DEFAULT_DB,
):
    """Save forecast data to an existing case."""
    with _connect(db_path) as connection:
        connection.execute(
            """
            UPDATE cases
            SET forecast_json = ?, forecast_generated_at = ?, forecast_model_version = ?
            WHERE id = ?
            """,
            (forecast_json, datetime.now().isoformat(), model_version, case_id),
        )


def update_case_stage(case_id: int, *, stage: str, db_path=DEFAULT_DB):
    """Update the case's workflow stage."""
    with _connect(db_path) as connection:
        connection.execute(
            "UPDATE cases SET stage = ? WHERE id = ?", (stage, case_id)
        )


def list_cases(state_code, dist_code, court_no, *, db_path=DEFAULT_DB) -> list[dict]:
    """Return the selected court's filings, newest filing date first."""
    court = _court_key(state_code, dist_code, court_no)

    with _connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT id, filing_reference, filing_date, case_type,
                   cnr, intake_reference, source, stage,
                   forecast_json, forecast_generated_at, created_at, ready_at, completed_at
            FROM cases
            WHERE state_code = ? AND dist_code = ? AND court_no = ?
            ORDER BY filing_date DESC, id DESC
            """,
            court,
        ).fetchall()

    return [dict(row) for row in rows]


def count_cases_by_court(state_code, dist_code, court_no, *, db_path=DEFAULT_DB) -> int:
    """Count pending cases at a court."""
    court = _court_key(state_code, dist_code, court_no)
    with _connect(db_path) as connection:
        row = connection.execute(
            """SELECT COUNT(*) FROM cases
               WHERE state_code=? AND dist_code=? AND court_no=?
               AND stage NOT IN ('disposed', 'transferred')""",
            court,
        ).fetchone()
    return row[0] if row else 0



def count_cases_by_court(state_code, dist_code, court_no, *, db_path=DEFAULT_DB) -> int:
    """Count pending cases at a court."""
    court = _court_key(state_code, dist_code, court_no)
    with _connect(db_path) as connection:
        row = connection.execute(
            """SELECT COUNT(*) FROM cases
               WHERE state_code=? AND dist_code=? AND court_no=?
               AND stage NOT IN ('disposed', 'transferred')""",
            court,
        ).fetchone()
    return row[0] if row else 0