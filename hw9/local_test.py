"""Local check of server.py, no Google Cloud needed:   python hw9/local_test.py

The Google client libraries are replaced by stubs: a fake bucket holding pages/0.html ... pages/11999.html,
a Cloud Logging logger and a Pub/Sub publisher that only record what they get. Every case of the homework is
sent to the server and the status code, the Cloud Logging entry and the Pub/Sub message are checked.
"""
import http.client
import json
import sys
import threading
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = 18090

for name in ["google", "google.api_core", "google.api_core.exceptions", "google.cloud",
             "google.cloud.logging", "google.cloud.pubsub_v1", "google.cloud.storage"]:
    sys.modules[name] = types.ModuleType(name)


class NotFound(Exception):
    pass


sys.modules["google.api_core.exceptions"].NotFound = NotFound
for sub in ["logging", "pubsub_v1", "storage"]:
    setattr(sys.modules["google.cloud"], sub, sys.modules["google.cloud." + sub])
sys.path.insert(0, str(HERE))
import server as S                            # noqa: E402  (after the stubs)


class Blob:
    def __init__(self, name):
        self.name = name

    def download_as_bytes(self):
        stem = self.name.removeprefix("pages/").removesuffix(".html")
        if not (self.name.startswith("pages/") and stem.isdigit() and int(stem) <= 11999):
            raise NotFound(self.name)
        return f"<html>{self.name}</html>".encode()


logged, published = [], []
S.bucket = types.SimpleNamespace(blob=Blob)
S.cloud_log = types.SimpleNamespace(log_struct=lambda entry, severity: logged.append(severity))
S.publisher = types.SimpleNamespace(publish=lambda topic, data: published.append(json.loads(data)) or
                                    types.SimpleNamespace(result=lambda: None))
S.print = lambda *args, **kwargs: None        # keep the server's own log lines out of the test output
S.Handler.log_message = lambda self, *args: None
srv = S.ThreadingHTTPServer(("127.0.0.1", PORT), S.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def send(method, path, body=None, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    conn.request(method, path, body=body, headers=headers)
    r = conn.getresponse()
    r.read()
    conn.close()
    return r.status


# method, path, body, headers, expected status, expected Cloud Logging severity (None = no entry)
cases = [("GET", "528-zz-hw2/pages/7.html", None, {}, 200, None),   # the provided client: no leading slash
         ("GET", "/pages/7.html", None, {}, 200, None),
         ("POST", "/", '{"file": "pages/7.html"}', {"Content-Type": "application/json"}, 200, None),
         ("POST", "/", "file=pages/7.html", {"Content-Type": "application/x-www-form-urlencoded"}, 200, None),
         ("GET", "/pages/12000.html", None, {}, 404, "WARNING"),
         *[(m, "/pages/7.html", None, {}, 501, "ERROR")
           for m in ["PUT", "DELETE", "HEAD", "CONNECT", "OPTIONS", "TRACE", "PATCH"]],
         ("GET", "/pages/7.html", None, {"X-country": "Iran"}, 400, "CRITICAL"),
         ("GET", "/pages/7.html", None, {"X-country": "South Sudan"}, 200, None)]
for method, path, body, headers, want, severity in cases:
    before = len(logged)
    status = send(method, path, body, **headers)
    entry = logged[before:]
    note = body or (f"X-country: {headers['X-country']}" if "X-country" in headers else "")
    print(f"{method:7} {path:26} {note:26} -> {status}   Cloud Logging: {entry[0] if entry else '-'}")
    assert status == want and entry == ([severity] if severity else []), (method, path, status, entry)
assert len(published) == 1 and published[0]["country"] == "Iran" and published[0]["file"] == "pages/7.html"
print(f"Pub/Sub message for service 2: {published[0]}")
srv.shutdown()
print("All checks passed.")
