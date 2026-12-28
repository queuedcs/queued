import io
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import app  # noqa: E402

TMP = Path("/tmp/qsharedtest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
app.DATA = TMP
(TMP / "shares").mkdir(parents=True)
TOKEN = "AbCdEfGhIjKlMnOpQrStUvWx"
(TMP / "shares" / (TOKEN + ".zip")).write_bytes(b"PK\x03\x04shared-zip-bytes")


def handler():
    h = object.__new__(app.Handler)
    h.client_address = ("127.0.0.1", 12345)
    h.wfile = io.BytesIO()
    cap = {}
    h.send_response = lambda code: cap.update(status=code)
    h.send_header = lambda k, v: cap.setdefault("headers", {}).__setitem__(k, v)
    h.end_headers = lambda: None
    h.send_json = lambda obj, status=200, headers=None: cap.update(status=status, obj=obj)
    return h, cap


h, cap = handler()
h.serve_shared({"k": [TOKEN]})
print("served:", cap.get("status"), cap.get("headers"))
assert cap.get("status") == 200
assert h.wfile.getvalue() == b"PK\x03\x04shared-zip-bytes"
assert cap["headers"]["Content-Type"] == "application/zip"
assert cap["headers"]["Content-Disposition"] == 'attachment; filename="Queued.zip"'
assert cap["headers"]["Content-Length"] == str(len(b"PK\x03\x04shared-zip-bytes"))

for q in ({}, {"k": ["short"]}, {"k": ["../" + TOKEN]}, {"k": ["Z" * 24]}):
    h, cap = handler()
    h.serve_shared(q)
    assert cap.get("status") == 404, (q, cap)

# Public route must be dispatched before the private-access gate.
src = (ROOT / "app.py").read_text(encoding="utf-8")
assert src.index('if path == "/shared":') < src.index("if not self.access_ok() and not")
print("SHARED LINK TEST: ALL PASS")
