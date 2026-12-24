"""A note from a grown-up's phone, shown the next time the alarm rings: written after the kid is in bed, without going
back into the room.

Off until a grown-up turns it on (behind the PIN). Until then nothing on the network can reach Command Center. Turned
on, it opens one small door, separate from the touchscreen's server: a page on the home network that can read and write
that one note, and see when the alarm next rings. It has no way to the settings, the location or the logbook.

The door needs a key: a long random code, inside the QR code the grown-up scans. It sits after the # in the address,
the part a browser never sends. The page sends it only as a header, so another web page open on the phone can't use it.
The home network carries it unencrypted, which is why it opens this door only, and never the PIN's.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import os
import secrets
import socket
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .config import clean

NOTE_MAX = 160
PORT = 8082                                 # or SKYWAVE_PHONE_PORT
PAGE = Path(__file__).resolve().parents[1] / "ui" / "phone.html"


class Notes:
    """The waiting note, the one on show, and the phones' key. On disk (DATA_DIR/phone.json, readable by this user only) so
    a power cut doesn't lose a note; in memory in demo mode (path None).

    The alarm asks here for its note, so nothing here may keep it waiting: `_lock` guards memory only and is never held
    while the disk is busy, and showing a note saves in the background."""

    def __init__(self, path: Path | None):
        self.path, self._lock, self._disk = path, threading.Lock(), threading.Lock()
        self._data = {"key": "", "note": "", "ring": "", "showing": ""}
        try:
            raw = json.loads(path.read_text()) if path else {}
        except (OSError, ValueError, RecursionError):
            raw = {}
        if isinstance(raw, dict):
            for k in ("key", "ring"):
                self._data[k] = raw[k] if isinstance(raw.get(k), str) else ""
            for k in ("note", "showing"):
                self._data[k] = clean(raw.get(k), NOTE_MAX) or ""

    def _save(self, **new) -> None:
        if not self.path:
            return
        with self._disk:                                # a new file, swapped in: a power cut leaves the old one or the new
            with self._lock:
                data = self._data | new
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(data, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)

    def _save_soon(self) -> None:
        def go():
            try:
                self._save()
            except OSError:
                pass                                    # the note may show once more after a restart; the alarm goes on
        threading.Thread(target=go, daemon=True).start()

    @property
    def key(self) -> str:
        return self._data["key"]

    @property
    def note(self) -> str:
        return self._data["note"]

    def new_key(self) -> str:
        with self._lock:
            self._data["key"] = key = secrets.token_urlsafe(16)
        self._save()
        return key

    def off(self) -> None:
        with self._lock:
            self._data["key"] = ""                      # a note already waiting still shows
        self._save()

    def write(self, text: str, key=None) -> bool:
        """Leave a note. It's there once it's safely on disk: if that fails, the note that was waiting still is, and the
        phone is told. With a key, only if it still opens the door: a phone cut off while it was sending doesn't get
        its note in."""
        if key is not None and not self.opens(key):
            return False
        self._save(note=text)
        with self._lock:
            ok = key is None or self.opens(key)
            if ok:
                self._data["note"] = text
        if not ok:
            self._save()
        return ok

    def show(self, ring: str) -> str:
        """The note for this ring ("1:2026-12-25:07:00": which alarm, day and time). The first ring to ask gets the
        waiting note, and it's that ring's for good: one written while it rings waits for the next."""
        with self._lock:
            d = self._data
            changed = d["ring"] != ring and bool(d["note"] or d["showing"])
            if changed:
                d.update(ring=ring, showing=d["note"], note="")
            text = d["showing"] if d["ring"] == ring else ""
        if changed:
            self._save_soon()
        return text

    def done(self) -> None:
        """That ring was silenced: its note never comes back, even if the alarm is moved to later the same day."""
        with self._lock:
            had, self._data["showing"] = self._data["showing"], ""
        if had:
            self._save_soon()

    def opens(self, key) -> bool:
        return bool(self.key) and isinstance(key, str) and hmac.compare_digest(key.encode(), self.key.encode())


def home_address() -> str | None:
    """This computer's address on the home network. Nothing is sent: choosing a route is enough to learn it."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))                 # an address set aside for examples: never a real computer
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith(("127.", "0.")) else ip


def own_host(host: str) -> bool:
    """An address a phone at home would use: numbers, or a .local name. Any other name is a web page trying a DNS trick."""
    name = (urlparse(f"//{host}").hostname or "") if host else ""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return name.endswith(".local") or name == "localhost"


class Handler(BaseHTTPRequestHandler):
    timeout = 10                                        # a phone that goes quiet mid-request doesn't hold a thread
    MAX_BODY = 4096

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                                    "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, body: dict) -> None:
        self._send(code, json.dumps(body).encode(), "application/json")

    def handle(self):
        try:
            super().handle()
        except OSError:                                 # the phone went away mid-answer
            pass

    def _note(self) -> dict:
        return {"note": self.server.notes.note, "next": self.server.next_ring(), "max": NOTE_MAX}

    def _allowed(self) -> bool:
        if not own_host(self.headers.get("Host") or ""):
            self._json(403, {"error": "Scan the code on Command Center again."})
        elif urlparse(self.path).path == "/api/note" and not self.server.notes.opens(self.headers.get("X-Skywave-Key")):
            self._json(403, {"error": "This phone's code doesn't work any more. Scan the new one on Command Center."})
        else:
            return True
        return False

    def do_GET(self):
        path = urlparse(self.path).path
        if not self._allowed():
            return
        if path == "/":
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/note":
            return self._json(200, self._note())
        self._json(404, {"error": "not found"})

    def do_POST(self):
        self.close_connection = True                    # a refused body is never read as the next request
        if not self._allowed():
            return
        if urlparse(self.path).path != "/api/note":
            return self._json(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if 0 < n <= self.MAX_BODY else None
        except ValueError:
            body = None
        text = clean(body.get("note"), NOTE_MAX) if isinstance(body, dict) else None
        if text is None:
            return self._json(400, {"error": f"A note is up to {NOTE_MAX} characters."})
        try:
            if not self.server.notes.write(text, self.headers.get("X-Skywave-Key") or ""):
                return self._allowed()                  # the code was changed while this was on its way: say so
        except OSError:
            return self._json(500, {"error": "Command Center couldn't save it. Try again."})
        self._json(200, self._note())


class FewAtOnce(ThreadingHTTPServer):
    """A handful of connections at a time, the rest turned away: a broken or unfriendly device on the network can't use
    up what the alarm clock, in the same program, needs."""
    daemon_threads = True
    MOST = 8

    def __init__(self, *a):
        self._free = threading.BoundedSemaphore(self.MOST)
        super().__init__(*a)

    def process_request(self, request, client_address):
        if not self._free.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except BaseException:                           # no thread to answer with
            self._free.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._free.release()


class Door:
    """The phones' server: running only while a grown-up has it turned on."""

    def __init__(self, notes: Notes, next_ring, everyone: bool = True, port: int | None = None):
        self.notes, self.next_ring, self.everyone = notes, next_ring, everyone
        self.port, self._srv, self._lock = port, None, threading.Lock()

    def open(self) -> bool:
        with self._lock:
            if self._srv:
                return True
            try:
                port = int(os.environ.get("SKYWAVE_PHONE_PORT") or PORT) if self.port is None else self.port
                srv = FewAtOnce(("0.0.0.0" if self.everyone else "127.0.0.1", port), Handler)
            except (OSError, ValueError, OverflowError):    # taken, or not a port: no phone notes, and the clock goes on
                return False
            srv.notes, srv.next_ring = self.notes, self.next_ring
            try:
                threading.Thread(target=srv.serve_forever, daemon=True).start()
            except RuntimeError:                            # no room for another thread
                srv.server_close()
                return False
            self._srv, self.port = srv, srv.server_address[1]        # only once it's running: close() waits for it to stop
            return True

    def close(self) -> None:
        with self._lock:
            srv, self._srv = self._srv, None
        if srv:
            srv.shutdown()
            srv.server_close()

    @property
    def is_open(self) -> bool:
        return self._srv is not None

    def address(self) -> str | None:
        ip = home_address() if self.everyone else "127.0.0.1"
        return f"http://{ip}:{self.port}/#{self.notes.key}" if ip and self.is_open and self.notes.key else None


DOES = ("phone", "phone-on", "phone-new", "phone-off")
_one_grownup = threading.Lock()                         # one change at a time, apart from the alarm's lock


def grownup(door: Door, do: str) -> tuple[int, dict]:
    """The grown-ups screen's "Notes from your phone" (the PIN has been checked)."""
    with _one_grownup:
        if do == "phone-off":
            door.close()
            door.notes.off()
        elif do in ("phone-on", "phone-new"):
            if do == "phone-new" or not door.notes.key:
                door.notes.new_key()
            if not door.open():
                return 500, {"error": "Couldn't turn it on. Turn Command Center off and on, then try again."}
        return 200, {"ok": True, "phone": state(door)}


def state(door: Door) -> dict:
    """{"on", "url", "qr"}: the QR code as an SVG drawing. No url: Command Center isn't on the home network."""
    url = door.address()
    if url is None:
        return {"on": bool(door.notes.key), "url": None, "qr": None}
    import segno
    qr = segno.make(url, error="m", micro=False)
    return {"on": True, "url": url.split("#")[0], "qr": qr.svg_inline(omitsize=True, border=4, dark="#000", light="#fff")}


def ring_text(iso: str | None) -> str | None:
    """"Fri 7:00 AM", for the phone."""
    if not iso:
        return None
    t = datetime.fromisoformat(iso)
    return f"{t:%a} {t.hour % 12 or 12}:{t:%M} {'AM' if t.hour < 12 else 'PM'}"
