"""Trusted local administrator CLI. Do not expose via HTTP or shared shell."""
import argparse
import json

from echo import Service, Reject
from pilot_access import AccessDenied, issue, migrate, revoke
from pilot_bind import bindings, resolve_form
from pilot_staff import mint
from pilot_guest_http import guest_app, serve_loopback


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True)
    subs = p.add_subparsers(dest="command", required=True)
    member = subs.add_parser("set-member")
    member.add_argument("project")
    member.add_argument("principal")
    member.add_argument("role", choices=("owner", "operator", "viewer", "remove"))
    create = subs.add_parser("issue")
    for field in ("principal", "project", "run", "form"):
        create.add_argument(field)
    create.add_argument("audience", choices=("participant", "executor"))
    create.add_argument("--ttl", type=int, default=86400)
    remove = subs.add_parser("revoke")
    for field in ("principal", "project", "grant"):
        remove.add_argument(field)
    employee = subs.add_parser("issue-staff")
    employee.add_argument("project")
    employee.add_argument("principal")
    employee.add_argument("--ttl", type=int, default=86400)
    employee_stop = subs.add_parser("revoke-staff")
    employee_stop.add_argument("staff_id")
    host = subs.add_parser("serve")
    host.add_argument("--port", type=int, default=8767)
    a = p.parse_args()
    service = Service(a.db)
    conn = service.db()
    try:
        migrate(conn)
        with conn:
            if a.command == "set-member":
                if a.role == "remove":
                    conn.execute("DELETE FROM project_member WHERE project_id=? AND principal=?", (a.project, a.principal))
                else:
                    conn.execute("""INSERT INTO project_member VALUES (?,?,?)
                        ON CONFLICT(project_id,principal) DO UPDATE SET role=excluded.role""",
                        (a.project, a.principal, a.role))
            elif a.command == "issue-staff":
                staff = mint(conn, a.project, a.principal, a.ttl)
            elif a.command == "revoke-staff":
                import time
                if not conn.execute("UPDATE pilot_staff_token SET revoked=COALESCE(revoked,?) WHERE id=?",(int(time.time()),a.staff_id)).rowcount:
                    raise AccessDenied("员工凭证不存在")
            elif a.command == "issue":
                grant, token = issue(conn, a.principal, (a.project,a.run,a.form,a.audience), resolve_form, a.ttl)
            elif a.command == "revoke":
                revoke(conn, a.principal, a.project, a.grant)
        if a.command == "issue-staff":
            print(json.dumps(staff))
        if a.command == "issue":
            print(json.dumps({"grant_id": grant, "path": "/g/" + token}))
    except (AccessDenied, ValueError) as exc:
        p.exit(2, str(exc) + "\n")
    finally:
        conn.close()
    if a.command == "serve":
        read, submit = bindings(service, Reject)
        serve_loopback(guest_app(service.db, resolve_form, read, submit), a.port)


if __name__ == "__main__":
    main()
