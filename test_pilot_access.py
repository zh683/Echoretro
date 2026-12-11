import csv
import io
import sqlite3
import unittest
from wsgiref.util import setup_testing_defaults

from pilot_access import *
from pilot_guest_http import guest_app
from pilot_bind import bindings, resolve_form


class PilotTest(unittest.TestCase):
    def setUp(self):
        uri = f"file:pilot-{id(self)}?mode=memory&cache=shared"
        self.connect = lambda: sqlite3.connect(uri, uri=True)
        self.conn = self.connect()
        self.addCleanup(self.conn.close)
        migrate(self.conn)
        self.conn.execute("INSERT INTO project_member VALUES ('p','alice','operator'),('q','bob','operator')")
        self.conn.execute("CREATE TABLE responses(body TEXT)")
        self.conn.commit()
        self.scope = ("p", "r", "f", "guest")
        self.resolve = lambda _, *keys: "p" if keys == self.scope[1:] else None

    def test_isolation_expiry_and_revocation(self):
        with self.assertRaises(AccessDenied):
            issue(self.conn, "bob", self.scope, self.resolve)
        with self.assertRaises(AccessDenied):
            issue(self.conn, "alice", ("p","other","f","guest"), self.resolve)
        grant, token = issue(self.conn, "alice", self.scope, self.resolve, 60, 100)
        self.conn.commit()
        with guest_transaction(self.conn, token, self.resolve, now=159) as scope:
            self.assertEqual(scope, self.scope)
        with self.assertRaises(AccessDenied):
            with guest_transaction(self.conn, token, self.resolve, now=160):
                pass
        with self.assertRaises(AccessDenied):
            revoke(self.conn, "bob", "q", grant, 125)
        revoke(self.conn, "alice", "p", grant, 125)
        self.conn.commit()
        with self.assertRaises(AccessDenied):
            with guest_transaction(self.conn, token, self.resolve, now=126):
                pass

    def test_csv(self):
        resolve = lambda _, r: "p" if r == "r" else None
        tasks = lambda *_: [{"node_id":"N","title":" =6+7"}]
        with self.assertRaises(AccessDenied):
            export_tasks(self.conn, "bob", "r", resolve, tasks)
        out = export_tasks(self.conn, "alice", "r", resolve, tasks).decode("utf-8-sig")
        self.assertEqual(next(csv.DictReader(io.StringIO(out)))["title"], "' =6+7")

    def test_authoritative_binding(self):
        self.conn.executescript("""
        CREATE TABLE execution_run(run_id TEXT, project TEXT, state TEXT);
        CREATE TABLE execution_survey(run_id TEXT, activity TEXT);
        CREATE TABLE activity(id TEXT, version TEXT, open INTEGER);
        CREATE TABLE invitation(token TEXT, activity TEXT, role TEXT);
        CREATE TABLE form_spec(token TEXT, activity TEXT, version TEXT);
        INSERT INTO execution_run VALUES ('r','p','closed');
        INSERT INTO execution_survey VALUES ('r','f');
        INSERT INTO activity VALUES ('f','v',1);
        INSERT INTO invitation VALUES ('private-legacy-token','f','participant');
        INSERT INTO form_spec VALUES ('private-legacy-token','f','v');
        """)
        scope = ("p", "r", "f", "participant")
        class FakeService:
            def run(_, db, op, actor, data):
                self.assertEqual(data["token"], "private-legacy-token")
                if op == "form":
                    return {"survey_version": "v", "questions": [{"id": "q", "text": "反馈"}]}
                self.assertEqual(data["survey_version"], "v")
                db.execute("INSERT INTO responses VALUES (?)", (data["answers"]["q"],))
        _, token = issue(self.conn, "alice", scope, resolve_form)
        self.conn.commit()
        read, submit = bindings(FakeService(), ValueError)
        with guest_transaction(self.conn, token, resolve_form, write=True) as verified:
            self.assertEqual(read(self.conn, verified)[0]["id"], "q")
            submit(self.conn, verified, {"q": "有效"})
        self.conn.execute("UPDATE activity SET open=0")
        self.conn.commit()
        with self.assertRaises(AccessDenied):
            with guest_transaction(self.conn, token, resolve_form, write=True):
                pass

    def test_http(self):
        grant, token = issue(self.conn, "alice", self.scope, self.resolve)
        self.conn.commit()
        app = guest_app(self.connect, self.resolve, lambda *_: [{"id":"q1","title":"<script>"}],
                        lambda db, scope, answers, nonce: db.execute("INSERT INTO responses VALUES (?)", (answers["q1"],)))
        def request(path, method="GET", body=b""):
            env = {}
            setup_testing_defaults(env)
            env.update(PATH_INFO=path, REQUEST_METHOD=method, CONTENT_LENGTH=str(len(body)),
                       CONTENT_TYPE="application/x-www-form-urlencoded", **{"wsgi.input":io.BytesIO(body)})
            status = []
            result = b"".join(app(env, lambda *args: status.append(args)))
            return status[0][0], result
        path = "/g/" + token
        self.assertIn(b"&lt;script&gt;", request(path)[1])
        self.assertEqual(request("/admin")[0], "404 Not Found")
        self.assertEqual(request(path,"POST",b"other=bad")[0], "400 Bad Request")
        self.assertEqual(request(path,"POST",b"q1=good&_echo_nonce=abcdefghijklmnopqrstuv")[0], "200 OK")
        self.assertEqual(self.conn.execute("SELECT body FROM responses").fetchall(), [("good",)])
        revoke(self.conn, "alice", "p", grant)
        self.conn.commit()
        self.assertEqual(request(path,"POST",b"q1=bad")[0], "404 Not Found")


if __name__ == "__main__":
    unittest.main()
