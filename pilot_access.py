"""Internal pilot access boundary. Use trusted authenticated principals only."""
import csv
import hashlib
import io
import secrets
import time
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS project_member(
  project_id TEXT NOT NULL, principal TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('viewer','operator','owner')),
  PRIMARY KEY(project_id, principal)
);
CREATE TABLE IF NOT EXISTS guest_grant(
  id TEXT PRIMARY KEY, digest BLOB NOT NULL UNIQUE,
  project_id TEXT NOT NULL, run_id TEXT NOT NULL,
  form_id TEXT NOT NULL, audience TEXT NOT NULL,
  expires INTEGER NOT NULL, revoked INTEGER
);
"""
ROLES = {"viewer": 0, "operator": 1, "owner": 2}


class AccessDenied(Exception):
    pass


def migrate(conn):
    conn.executescript(SCHEMA)


def require_member(conn, principal, project_id, role="viewer"):
    row = conn.execute(
        "SELECT role FROM project_member WHERE project_id=? AND principal=?",
        (project_id, principal),
    ).fetchone()
    if not row or ROLES[row[0]] < ROLES[role]:
        raise AccessDenied("无权访问该项目")


def _digest(token):
    return hashlib.sha256(token.encode("ascii")).digest()


def issue(conn, principal, scope, resolve_form, ttl=86400, now=None):
    """resolve_form(conn, run_id, form_id, audience) returns authoritative project ID."""
    project_id, run_id, form_id, audience = scope
    require_member(conn, principal, project_id, "operator")
    if type(ttl) is not int or not 1 <= ttl <= 7 * 86400:
        raise ValueError("有效期须为 1 秒至 7 天")
    if project_id != resolve_form(conn, run_id, form_id, audience):
        raise AccessDenied("此表单不属于指定活动场次")
    now = int(time.time()) if now is None else now
    token, grant_id = secrets.token_urlsafe(24), secrets.token_hex(16)
    conn.execute("INSERT INTO guest_grant VALUES (?,?,?,?,?,?,?,NULL)",
                 (grant_id, _digest(token), *scope, now + ttl))
    return grant_id, token


def revoke(conn, principal, project_id, grant_id, now=None):
    require_member(conn, principal, project_id, "operator")
    row = conn.execute(
        "UPDATE guest_grant SET revoked=COALESCE(revoked,?) WHERE id=? AND project_id=?",
        (int(time.time()) if now is None else now, grant_id, project_id),
    )
    if not row.rowcount:
        raise AccessDenied("分享链接不存在")


@contextmanager
def guest_transaction(conn, token, resolve_form, *, write=False, now=None):
    """Serialize revocation against response writes. Caller supplies idle connection."""
    if (not isinstance(token, str) or len(token) != 32 or
            not token.isascii() or not all(c.isalnum() or c in "-_" for c in token)):
        raise AccessDenied("分享链接无效")
    conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        now = int(time.time()) if now is None else now
        row = conn.execute(
            """SELECT project_id,run_id,form_id,audience FROM guest_grant
               WHERE digest=? AND revoked IS NULL AND expires>?""",
            (_digest(token), now),
        ).fetchone()
        if not row or row[0] != resolve_form(conn, row[1], row[2], row[3]):
            raise AccessDenied("分享链接无效")
        yield tuple(row)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


class InternalTasksCSV:
    columns = ("run_id", "node_id", "title", "owner", "due_at", "status", "acceptance")

    def render(self, run_id, tasks):
        def cell(value):
            value = "" if value is None else str(value)
            trimmed = value.lstrip()
            return "'" + value if trimmed.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) or value.startswith(("\t", "\r", "\n")) else value

        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow(self.columns)
        for task in tasks:
            writer.writerow([cell(run_id), *(cell(task.get(key)) for key in self.columns[1:])])
        return out.getvalue().encode("utf-8-sig")


def export_tasks(conn, principal, run_id, resolve_run, fetch_tasks, adapter=None):
    project_id = resolve_run(conn, run_id)
    if not project_id:
        raise AccessDenied("无权访问该项目")
    require_member(conn, principal, project_id)
    return (adapter or InternalTasksCSV()).render(run_id, fetch_tasks(conn, run_id))
