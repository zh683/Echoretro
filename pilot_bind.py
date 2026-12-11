"""Echoretro run-survey adapter. Keep all legacy invitation material server-side."""
from pilot_access import AccessDenied


def _locked_invitation(conn, run_id, form_id, audience):
    return conn.execute("""SELECT r.project,i.token FROM execution_survey AS s
        JOIN execution_run AS r ON r.run_id=s.run_id
        JOIN activity AS a ON a.id=s.activity
        JOIN invitation AS i ON i.activity=a.id
        JOIN form_spec AS f ON f.token=i.token AND f.activity=a.id AND f.version=a.version
        WHERE r.run_id=? AND a.id=? AND i.role=? AND a.open=1
          AND r.state='closed'""", (run_id, form_id, audience)).fetchone()


def resolve_form(conn, run_id, form_id, audience):
    row = _locked_invitation(conn, run_id, form_id, audience)
    return row[0] if row else None


def bindings(service, Reject):
    def call(conn, scope, op, answers=None, nonce=None):
        project, run, form, audience = scope
        row = _locked_invitation(conn, run, form, audience)
        if not row or row[0] != project:
            raise AccessDenied("问卷链接无效")
        try:
            fields = {"token": row[1]}
            if answers is not None:
                spec = service.run(conn, "form", "public", fields)
                fields.update(answers=answers, survey_version=spec["survey_version"])
                if nonce is not None:fields["nonce"]=nonce
            return service.run(conn, op, "public", fields)
        except Reject as exc:
            raise ValueError("答案无效") from exc

    def read_form(conn, scope):
        return call(conn, scope, "form")["questions"]

    def submit(conn, scope, answers, nonce=None):
        return call(conn, scope, "feedback", answers, nonce)

    return read_form, submit
