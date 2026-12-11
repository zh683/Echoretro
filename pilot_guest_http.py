"""Loopback-only guest app; employee actions are not routed here."""
from html import escape
import base64
import hashlib
import re
import secrets
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server, WSGIRequestHandler

from pilot_access import AccessDenied, guest_transaction


_SCRIPT = """(function(){const form=document.querySelector('form');
function update(){for(const group of form.querySelectorAll('fieldset')){
const parent=group.dataset.parent;
const source=parent&&form.elements.namedItem(parent);
const active=!parent||(source&&!source.closest('fieldset').disabled&&JSON.parse(group.dataset.values).includes(source.value));
group.disabled=!active;group.hidden=!active;
}}
form.addEventListener('change',update);update();})();"""
_SCRIPT_HASH = base64.b64encode(hashlib.sha256(_SCRIPT.encode()).digest()).decode()


def _field(field):
    import json
    name = escape(field["id"])
    kind = field.get("type", "text")
    title = escape(field.get("text", field.get("title", "")))
    when = field.get("when")
    gate = (f' data-parent="{escape(when["question"])}" data-values="{escape(json.dumps(when["options"]))}" disabled hidden' if when else "")
    required = " required" if field.get("required") else ""
    if kind == "single":
        options = "".join(f'<option value="{escape(code)}">{escape(label)}</option>' for code, label in field["options"])
        inputs = f'<select name="{name}" aria-label="{title}"{required}><option value="">请选择</option>{options}</select>'
    elif kind == "multiple":
        inputs = "".join(f'<label><input type="checkbox" name="{name}" value="{escape(code)}">{escape(label)}</label><br>' for code, label in field["options"])
    elif kind == "number":
        inputs = f'<input name="{name}" aria-label="{title}" inputmode="decimal" maxlength="12"{required}>'
    else:
        inputs = f'<textarea maxlength="1200" name="{name}" aria-label="{title}"{required}></textarea>'
    return f'<fieldset{gate}><legend>{title}</legend>{inputs}</fieldset>'


def guest_app(connect, resolve_form, read_form, submit):
    """Callbacks share the transaction and must not commit.
    read_form returns public questions; submit receives normalized answers and a per-grant retry ID.
    """
    def app(env, start):
        method = env.get("REQUEST_METHOD")
        def finish(status, markup):
            body = markup.encode("utf-8")
            start(status, [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Cache-Control", "no-store"),
                ("Referrer-Policy", "no-referrer"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Security-Policy", f"default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; script-src 'sha256-{_SCRIPT_HASH}'"),
            ])
            return [body]
        if env.get("PATH_INFO", "").count("/") != 2 or not env["PATH_INFO"].startswith("/g/"):
            return finish("404 Not Found", "页面不存在")
        token = env["PATH_INFO"].split("/")[-1]
        if method not in ("GET", "POST"):
            return finish("405 Method Not Allowed", "不支持的请求方法")
        try:
            conn = connect()
            try:
                with guest_transaction(conn, token, resolve_form, write=method == "POST") as scope:
                    fields = list(read_form(conn, scope))
                    if method == "POST":
                        if env.get("CONTENT_TYPE", "").split(";")[0] != "application/x-www-form-urlencoded":
                            return finish("415 Unsupported Media Type", "不支持的表单格式")
                        length = int(env.get("CONTENT_LENGTH") or "-1")
                        if not 0 <= length <= 65536:
                            return finish("413 Payload Too Large", "提交内容太长")
                        raw = env["wsgi.input"].read(length).decode("utf-8")
                        values = parse_qs(raw, keep_blank_values=True, strict_parsing=True,
                                          errors="strict", max_num_fields=100)
                        attempt=values.pop("_echo_nonce",[])
                        if len(attempt)!=1 or not re.fullmatch(r"[A-Za-z0-9_-]{22}",attempt[0]):
                            return finish("400 Bad Request", "请重新打开问卷再提交")
                        nonce="g_"+hashlib.sha256(token.encode("ascii")).hexdigest()[:24]+"_"+attempt[0]
                        kinds = {f["id"]: f.get("type", "text") for f in fields}
                        if not values or not values.keys() <= kinds.keys() or any(
                            (len(v) != 1 and kinds[k] != "multiple") or any(len(x) > 1200 for x in v)
                            for k, v in values.items()
                        ):
                            return finish("400 Bad Request", "请检查填写内容")
                        submit(conn, scope, {k: v if kinds[k] == "multiple" else v[0] for k, v in values.items()}, nonce)
                    else:
                        hidden = '<input type="hidden" name="_echo_nonce" value="' + secrets.token_urlsafe(16) + '">'
                        labels = hidden + "".join(_field(f) for f in fields)
            finally:
                conn.close()
            if method == "POST":
                return finish("200 OK", "<!doctype html><meta charset=utf-8><h1>反馈已收到</h1>")
            return finish("200 OK", '<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>活动反馈</title><h1>活动反馈</h1><form method=post>' + labels + "<button>提交反馈</button></form><script>" + _SCRIPT + "</script></html>")
        except AccessDenied:
            return finish("404 Not Found", "链接无效或已过期")
        except (UnicodeError, ValueError):
            return finish("400 Bad Request", "请检查填写内容")
    return app


class _RedactedHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass  # Never pass bearer paths to default access logs.


def serve_loopback(app, port=8767):
    with make_server("127.0.0.1", port, app, handler_class=_RedactedHandler) as server:
        server.serve_forever()
