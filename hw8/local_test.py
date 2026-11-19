"""Local check of server.py and client.py, no Google Cloud needed:   python hw8/local_test.py

The Google client libraries are replaced by stubs (a fake bucket holding pages/0.html ... pages/11999.html).
1. Sends a few requests to the server and checks the status codes and the X-Server-Zone header.
2. Runs client.py against the server and stops the server for 3 s in the middle (like killing the web
   server on a VM); the client must report errors during the outage and answers again afterwards.
"""
import csv
import http.client
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = 18080
os.environ["ZONE"] = "local-zone"             # what vm_zone() returns when not on a GCE VM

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


published = []
S.bucket = types.SimpleNamespace(blob=Blob)
S.cloud_log = types.SimpleNamespace(log_struct=lambda entry, severity: None)
S.publisher = types.SimpleNamespace(publish=lambda topic, data: published.append(data) or
                                    types.SimpleNamespace(result=lambda: None))
S.ZONE = S.vm_zone()
S.print = lambda *args, **kwargs: None        # keep the server's own log lines out of the test output
S.Handler.log_message = lambda self, *args: None
sys.stdout.reconfigure(line_buffering=True)   # our lines and the client's lines in the right order


def start():
    srv = S.ThreadingHTTPServer(("127.0.0.1", PORT), S.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def stop(srv):
    srv.shutdown()
    srv.server_close()


def get(path, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    conn.request("GET", path, headers=headers)
    r = conn.getresponse()
    body = r.read()
    conn.close()
    return r.status, r.getheader("X-Server-Zone"), body


srv = start()
print("1. server responses")
checks = [("/healthz", {}, 200),
          ("528-zz-hw2/pages/7.html", {}, 200),           # the provided client sends no leading slash
          ("/528-zz-hw2/pages/7.html", {}, 200),
          ("528-zz-hw2/pages/12000.html", {}, 404),
          ("528-zz-hw2/pages/7.html", {"X-country": "Cuba"}, 400)]
for path, headers, want in checks:
    status, zone, body = get(path, **headers)
    print(f"   GET {path:28} {headers or ''!s:22} -> {status}  X-Server-Zone: {zone}")
    assert status == want and zone == "local-zone", (path, status, zone)
assert len(published) == 1 and b"Cuba" in published[0]
print("   OK: status codes, zone header on every response, 1 Pub/Sub message for Cuba\n")

print("2. client.py, 0.5 s between requests; the server is stopped for 3 s in the middle")
run = Path(tempfile.gettempdir()) / "hw8_local_test.csv"
client = subprocess.Popen([sys.executable, str(HERE / "client.py"), "127.0.0.1", "-p", str(PORT),
                           "-n", "20", "--interval", "0.5", "--csv", str(run)])
time.sleep(3)
stop(srv)
print("   --- server stopped")
time.sleep(3)
srv = start()
print("   --- server started")
assert client.wait() == 0
with open(run, newline="") as f:
    rows = list(csv.DictReader(f))
errors = [r for r in rows if r["error"]]
assert len(rows) == 20 and errors, "the client saw no errors while the server was down"
assert rows[-1]["status"] and rows[-1]["zone"] == "local-zone", "no answer after the restart"
stop(srv)
print(f"\nOK: {len(errors)} errors during the outage, answers before and after it. All checks passed.")
