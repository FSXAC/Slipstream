import sqlite3
import sys
import uuid
from pathlib import Path

from flask import Flask, abort, flash, redirect, render_template, request, url_for

sys.path.insert(0, str(Path(__file__).parent.parent))

from config.settings import DB_PATH
from db.init import get_connection, init_db

app = Flask(__name__)
app.secret_key = "slipstream-debug-local"

DATA_TABLES = [
    "tasks",
    "habits",
    "habit_completions",
    "habit_stacks",
    "recurring",
    "print_log",
    "shopping_items",
]
ALLOWED_TABLES = frozenset(DATA_TABLES)
TASK_OPEN_STATUSES = ("inbox", "backlog", "printed")
TASK_CLOSED_STATUSES = ("done", "cancelled")
VALID_SORT_DIRS = {"asc", "desc"}


@app.context_processor
def inject_nav():
    return {"nav_tables": DATA_TABLES}


def _get_columns(table: str) -> list[dict]:
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    finally:
        conn.close()


def _get_task_counts(conn) -> dict:
    ph_open = ",".join("?" * len(TASK_OPEN_STATUSES))
    ph_closed = ",".join("?" * len(TASK_CLOSED_STATUSES))
    open_n = conn.execute(
        f"SELECT COUNT(*) FROM tasks WHERE status IN ({ph_open})", TASK_OPEN_STATUSES
    ).fetchone()[0]
    closed_n = conn.execute(
        f"SELECT COUNT(*) FROM tasks WHERE status IN ({ph_closed})", TASK_CLOSED_STATUSES
    ).fetchone()[0]
    return {"open": open_n, "closed": closed_n, "total": open_n + closed_n}


@app.route("/")
def index():
    conn = get_connection()
    try:
        tables = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in DATA_TABLES}
        task_counts = _get_task_counts(conn)
    finally:
        conn.close()
    return render_template("index.html", tables=tables, task_counts=task_counts)


@app.route("/<table>")
def table_view(table):
    if table not in ALLOWED_TABLES:
        abort(404)
    columns = _get_columns(table)
    valid_cols = {c["name"] for c in columns}

    sort_col = request.args.get("sort", "")
    sort_dir = request.args.get("dir", "asc")
    if sort_dir not in VALID_SORT_DIRS:
        sort_dir = "asc"

    task_counts = None
    status_filter = None
    if table == "tasks":
        raw = request.args.get("filter", "open")
        status_filter = raw if raw in ("open", "closed", "all") else "open"

    conn = get_connection()
    try:
        if table == "tasks":
            task_counts = _get_task_counts(conn)

        query = f"SELECT * FROM {table}"
        params: list = []
        if table == "tasks" and status_filter != "all":
            statuses = TASK_OPEN_STATUSES if status_filter == "open" else TASK_CLOSED_STATUSES
            ph = ",".join("?" * len(statuses))
            query += f" WHERE status IN ({ph})"
            params.extend(statuses)
        if sort_col and sort_col in valid_cols:
            query += f" ORDER BY {sort_col} {'DESC' if sort_dir == 'desc' else 'ASC'}"
        rows = [dict(r) for r in conn.execute(query, params).fetchall()]
    finally:
        conn.close()

    return render_template(
        "table.html",
        table=table,
        columns=columns,
        rows=rows,
        sort_col=sort_col,
        sort_dir=sort_dir,
        status_filter=status_filter,
        task_counts=task_counts,
    )


@app.route("/<table>/add", methods=["GET", "POST"])
def add_row(table):
    if table not in ALLOWED_TABLES:
        abort(404)
    columns = _get_columns(table)
    if request.method == "POST":
        values = {}
        for col in columns:
            name = col["name"]
            val = request.form.get(name, "").strip()
            if name == "id" and not val:
                val = str(uuid.uuid4())
            if val:
                values[name] = val
        col_str = ",".join(values.keys())
        placeholders = ",".join("?" * len(values))
        conn = get_connection()
        try:
            conn.execute(f"INSERT INTO {table} ({col_str}) VALUES ({placeholders})", list(values.values()))
            conn.commit()
            flash(f"Row added to {table}.", "success")
        except Exception as e:
            flash(f"Error: {e}", "error")
        finally:
            conn.close()
        return redirect(url_for("table_view", table=table))
    return render_template("form.html", table=table, columns=columns, row=None,
                           default_id=str(uuid.uuid4()), action="add")


@app.route("/<table>/<row_id>/edit", methods=["GET", "POST"])
def edit_row(table, row_id):
    if table not in ALLOWED_TABLES:
        abort(404)
    columns = _get_columns(table)
    if request.method == "POST":
        non_id = [col for col in columns if col["name"] != "id"]
        # Include all columns, treating empty string as NULL — this is a debug tool
        # and the user sees every column in the form. Columns with NOT NULL defaults
        # should always be filled in by the user when editing.
        values = {col["name"]: request.form.get(col["name"], "").strip() or None for col in non_id}
        set_clause = ", ".join(f"{name}=?" for name in values)
        conn = get_connection()
        try:
            conn.execute(f"UPDATE {table} SET {set_clause} WHERE id = ?", [*values.values(), row_id])
            conn.commit()
            flash("Row updated.", "success")
        except Exception as e:
            conn.rollback()
            flash(f"Error: {e}", "error")
        finally:
            conn.close()
        return redirect(url_for("table_view", table=table))
    conn = get_connection()
    try:
        row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        abort(404)
    return render_template("form.html", table=table, columns=columns, row=dict(row),
                           action="edit", row_id=row_id)


@app.route("/<table>/<row_id>/delete", methods=["POST"])
def delete_row(table, row_id):
    if table not in ALLOWED_TABLES:
        abort(404)
    conn = get_connection()
    try:
        conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
        conn.commit()
        flash("Row deleted.", "success")
    except Exception as e:
        flash(f"Error: {e}", "error")
    finally:
        conn.close()
    return redirect(url_for("table_view", table=table))


@app.route("/clear", methods=["POST"])
def clear_db():
    # Raw connection so we can disable FK checks; delete children before parents.
    conn = sqlite3.connect(str(DB_PATH))
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        for table in DATA_TABLES:
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
        flash("All rows deleted — schema and schema_version preserved.", "success")
    except Exception as e:
        flash(f"Error: {e}", "error")
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.close()
    return redirect(url_for("index"))


@app.route("/reset", methods=["POST"])
def reset_db():
    try:
        for suffix in ["", "-wal", "-shm"]:
            p = Path(str(DB_PATH) + suffix) if suffix else DB_PATH
            if p.exists():
                p.unlink()
        init_db()
        flash("Database dropped and re-initialized.", "success")
    except Exception as e:
        flash(f"Error: {e}", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=True)
