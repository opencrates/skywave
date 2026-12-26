"""Wi-Fi: a grown-up joins another network from the touchscreen (grown-ups screen, behind the PIN).

For a Command Center taken away from home: a relative's house, a hotel. Joining a network adds it to the ones the Pi
already remembers (NetworkManager keeps each as a saved connection), so the home network is still there to come back
to. Nothing is ever forgotten or overwritten here, except the connection a failed join just made.

Everything goes through `nmcli`, Raspberry Pi OS's own tool (Bookworm and newer use NetworkManager). Command Center
runs as the Pi's login, which the installer's polkit rule (deploy/polkit/) lets change Wi-Fi: its systemd service has no desktop
session, so NetworkManager would otherwise ask for a password. It talks to the machine
through a `Host` (see doctor.py), so the tests run against a pretend one. The password is handed to `nmcli` once and is
not kept by Command Center; NetworkManager stores it, as it does for any network. (While `nmcli` runs, the password is
in its command line, which another login on the same Pi could read for those few seconds; Command Center's Pi has one.)

A network that needs a user name as well as a password (school and work "802.1X" networks), a sign-in web page (hotels,
cafés), or an old WEP password isn't supported: the list says so rather than failing later.
"""
from __future__ import annotations

import re
import threading
import time
import unicodedata

from . import doctor

DOES = ("wifi", "wifi-join")
JOIN_SECONDS = 30                       # nmcli's own wait; the call is allowed a little longer
MAX_LISTED = 24
ONLINE_URL = "https://api.weather.gov/"                 # any one of the sky feeds: if it answers, the internet works
_one_change = threading.Lock()                          # one change at a time: a second tap is told to wait, never joins twice
CONTROL = "[\x00-\x1f\x7f]"
WIFI_TYPES = ("802-11-wireless", "wifi")                # what `nmcli connection show` calls a Wi-Fi connection (older: the first, newer: the second)
MAC_LIKE = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")    # `nmcli device wifi connect` takes this for a hardware address, not a name
NEED = ("org.freedesktop.NetworkManager.settings.modify.system", "org.freedesktop.NetworkManager.network-control")


def tricky(name: str) -> bool:
    """A name with a control or invisible character in it (such as the one that makes text run backwards): a list of
    networks must not show one that looks like another. Such a name can't be picked or joined."""
    return any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in name)


def split(line: str) -> list[str]:
    """One line of `nmcli -t`: fields split at colons, where a colon inside a value is written \\: and a backslash \\\\."""
    out, cur, i = [], [], 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            cur.append(line[i + 1])
            i += 2
            continue
        if c == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return out


def kind(security: str) -> str:
    """"open", "password" (WPA/WPA2/WPA3 with a shared password) or "unsupported" (needs a user name, or WEP)."""
    sec = (security or "").strip()
    if sec in ("", "--"):
        return "open"
    words = sec.upper().split()
    if "802.1X" in sec or "WEP" in words:
        return "unsupported"
    if all(w in ("OWE", "OWE-TM") for w in words):      # "enhanced open": encrypted, with no password to type
        return "open"
    return "password"


def saved(h: doctor.Host) -> list[dict] | None:
    """The Wi-Fi connections the Pi remembers: [{"name", "uuid", "ssid"}]. None if nmcli couldn't say (an empty list means
    there are none): a failed look must never read as "nothing is remembered"."""
    rc, out = h.run(["nmcli", "-t", "-f", "NAME,UUID,TYPE", "connection", "show"])
    if rc != 0:
        return None
    found = []
    for line in out.splitlines():
        f = split(line)
        if len(f) == 3 and f[2] in WIFI_TYPES:
            rc2, ssid = h.run(["nmcli", "-e", "no", "-g", "802-11-wireless.ssid", "connection", "show", "uuid", f[1]])
            ssid = ssid.rstrip("\r\n") if rc2 == 0 else ""          # (-e no: the name as it is, with no \: escapes; spaces count)
            found.append({"name": f[0], "uuid": f[1], "ssid": ssid or f[0]})
    return found


def active(h: doctor.Host) -> dict | None:
    """The Wi-Fi connection that is up now: {"name", "uuid"}, or None."""
    rc, out = h.run(["nmcli", "-t", "-f", "NAME,UUID,TYPE", "connection", "show", "--active"])
    for line in out.splitlines() if rc == 0 else []:
        f = split(line)
        if len(f) == 3 and f[2] in WIFI_TYPES:
            return {"name": f[0], "uuid": f[1]}
    return None


def networks(h: doctor.Host, remembered: list[dict], rescan: bool) -> list[dict]:
    """What the Pi can see, each name once (its strongest signal): [{"ssid", "signal", "kind", "in_use", "saved"}].
    The one in use first, then the remembered ones, then the strongest."""
    for again in ((rescan, False) if rescan else (False,)):         # a scan nmcli refuses ("too soon after the last") still has a list to show
        rc, out = h.run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan",
                         "yes" if again else "no"], timeout=25)
        if rc == 0:
            break
    best: dict[str, dict] = {}
    for line in out.splitlines() if rc == 0 else []:
        f = split(line)
        if len(f) != 4 or not f[2].isdigit() or not f[1] or tricky(f[1]):      # (a hidden network has no name)
            continue                                    # also a warning line nmcli printed beside the list
        n = {"ssid": f[1], "signal": min(100, int(f[2])), "kind": kind(f[3]), "in_use": f[0].strip() == "*"}
        old = best.get(n["ssid"])
        if old is None or n["signal"] > old["signal"]:
            best[n["ssid"]] = n | {"in_use": n["in_use"] or bool(old and old["in_use"])}
        elif n["in_use"]:
            old["in_use"] = True
    names = {r["ssid"] for r in remembered}
    for n in best.values():
        n["saved"] = n["ssid"] in names
    return sorted(best.values(), key=lambda n: (not n["in_use"], not n["saved"], -n["signal"], n["ssid"].lower()))[:MAX_LISTED]


def allowed(h: doctor.Host) -> bool | None:
    """May this login change Wi-Fi? None: NetworkManager isn't there (an older Raspberry Pi OS)."""
    rc, out = h.run(["nmcli", "-t", "general", "permissions"])
    if rc != 0:
        return None
    got = {}
    for line in out.splitlines():
        f = split(line)
        if len(f) == 2:
            got[f[0]] = f[1]
    return all(got.get(p) == "yes" for p in NEED)


def state(h: doctor.Host, rescan: bool = True) -> dict:
    """What the Wi-Fi screen shows: {"supported", "can", "connected", "saved": [names], "networks": [...]}."""
    can = allowed(h)
    if can is None:
        return {"supported": False, "can": False, "connected": None, "saved": [], "networks": []}
    remembered = saved(h) or []
    on = active(h)
    return {"supported": True, "can": can, "connected": on["name"] if on else None,
            "saved": [r["ssid"] for r in remembered], "networks": networks(h, remembered, rescan) if can else []}


def check_ssid(ssid) -> str | None:
    """Why this isn't a name nmcli can be given, or None."""
    if not isinstance(ssid, str) or not ssid or tricky(ssid):
        return "Pick a network."
    if len(ssid.encode()) > 32:
        return "A Wi-Fi name is at most 32 characters."
    if ssid.startswith("-"):
        return "Names that start with a dash aren't supported here."
    if MAC_LIKE.fullmatch(ssid):
        return "Command Center can't join a network whose name looks like a hardware address."
    return None


def check_password(password) -> str | None:
    if not isinstance(password, str) or re.search(CONTROL, password):
        return "Type the password again."
    if re.fullmatch(r"[0-9A-Fa-f]{64}", password) or 8 <= len(password) <= 63:
        return None
    return "A Wi-Fi password is 8 to 63 characters."


def explain(out: str, ssid: str) -> str:
    """Words for a person from what nmcli said (never including the password)."""
    low = out.lower()
    if "no network with ssid" in low:
        return f"Can't see {ssid} from here. Move closer, or check the name."
    if any(w in low for w in ("secrets were required", "802-1x", "4-way", "supplicant", "password", "no secrets")):
        return f"Couldn't join {ssid}. Is the password right?"
    if "timeout" in low or "timed out" in low:
        return f"{ssid} didn't answer in time. Try again, a little closer."
    return f"Couldn't join {ssid}. Try again."


def join(h: doctor.Host, ssid, password=None, hidden: bool = False, sleep=time.sleep) -> tuple[int, dict]:
    """Join `ssid`. A remembered network is joined with the password it already has; any other needs one (or none, for
    an open network). A failed join leaves things as they were: the connection it made is removed, a remembered
    network's old password is put back, and the one that was up is brought back."""
    if (no := check_ssid(ssid)):
        return 400, {"error": no}
    if password in ("", None):
        password = None
    elif (no := check_password(password)):
        return 400, {"error": no}
    if not _one_change.acquire(blocking=False):             # a second tap while one is under way: never a second join
        return 409, {"error": "Wi-Fi is changing right now. Wait a moment, then look again."}
    try:
        if allowed(h) is not True:
            return 409, {"error": "This Pi won't let Command Center change Wi-Fi. Run skywave-doctor over SSH."}
        before, was = saved(h), active(h)
        if before is None:                                   # without knowing what is remembered, nothing could be undone
            return 503, {"error": "Couldn't read this Pi's Wi-Fi. Try again in a moment."}
        known = next((r for r in before if r["ssid"] == ssid), None)
        seen = next((n for n in networks(h, before, rescan=False) if n["ssid"] == ssid), None)
        if seen and seen["kind"] == "unsupported":
            return 400, {"error": f"{ssid} needs a user name as well as a password. Command Center can't join it."}
        if not known and password is None and seen and seen["kind"] == "password":
            return 400, {"error": f"{ssid} needs a password."}
        h.run(["nmcli", "radio", "wifi", "on"])
        rc, out, old_psk = 0, "", None
        if known and password:                          # a new password for a network it remembers: replaces the old one
            _, got = h.run(["nmcli", "-s", "-e", "no", "-g", "802-11-wireless-security.psk", "connection", "show", "uuid", known["uuid"]])
            old_psk = got.rstrip("\r\n") or None                   # what to put back if the new one doesn't work
            rc, out = h.run(["nmcli", "connection", "modify", "uuid", known["uuid"], "wifi-sec.psk", password])
        if rc == 0:
            if known:
                cmd = ["nmcli", "--wait", str(JOIN_SECONDS), "connection", "up", "uuid", known["uuid"]]
            else:
                cmd = ["nmcli", "--wait", str(JOIN_SECONDS), "device", "wifi", "connect", ssid]
                cmd += ["password", password] if password else []
                cmd += ["hidden", "yes"] if hidden else []
            rc, out = h.run(cmd, timeout=JOIN_SECONDS + 20)
        if password:
            out = out.replace(password, "…")
        if rc != 0:
            if old_psk:                                   # (only a remembered network whose password was being replaced has one)
                h.run(["nmcli", "connection", "modify", "uuid", known["uuid"], "wifi-sec.psk", old_psk])
            kept = {r["uuid"] for r in before}
            for r in saved(h) or []:                    # (if the Pi can't say now, nothing is deleted)
                if r["uuid"] not in kept and r["ssid"] == ssid:        # the one this try made: nothing worth keeping
                    h.run(["nmcli", "connection", "delete", "uuid", r["uuid"]])
            back = True
            now = active(h) if was else None
            if was and (now or {}).get("uuid") != was["uuid"]:         # what was up isn't any more (or the failed try took it down)
                rc2, _ = h.run(["nmcli", "--wait", str(JOIN_SECONDS), "connection", "up", "uuid", was["uuid"]], timeout=JOIN_SECONDS + 20)
                back = rc2 == 0
            say = explain(out, ssid) + ("" if back else f" Command Center couldn't get back on {was['name']}: look at the list, or run skywave-doctor.")
            return 400, {"error": say, "again": bool(known), "wifi": state(h, rescan=False)}
        online = False
        for tries in range(3):                           # the network can take a few seconds to hand out an address
            online = h.reachable(ONLINE_URL, timeout=6)
            if online:
                break
            sleep(3)
        say = f"Joined {ssid}." + (" The internet answers." if online else " The internet didn't answer yet. Give it a minute, then check again.")
        return 200, {"ok": True, "say": say, "online": online, "wifi": state(h, rescan=False)}
    finally:
        _one_change.release()


def grownup(h: doctor.Host, body: dict) -> tuple[int, dict]:
    """The grown-ups screen's Wi-Fi (the PIN has been checked)."""
    if body.get("do") == "wifi-join":
        return join(h, body.get("ssid"), body.get("password"), body.get("hidden") is True)
    return 200, {"ok": True, "wifi": state(h, rescan=body.get("rescan") is not False and not _one_change.locked())}     # no scan while a join is under way: it can break the join


# ---------- a pretend Pi, for demo mode and the browser tests: the real machine is never touched ----------

class DemoHost(doctor.Host):
    """Answers like nmcli for a made-up house, grandparents' place and a hotel. Joining works with the password
    "grandparents" (and any 8 characters for the hotel's open-looking one: it needs none).

    Only the browser tests (e2e/play.spec.js) and the demo use this, so tools/mutation.py's changes inside it are not
    judged: nothing a family runs depends on it, and its answers are checked by the browser tests that read them."""

    NETS = [("Home Wi-Fi", 78, "WPA2"), ("Grandparents", 64, "WPA2 WPA3"), ("Corner Cafe", 40, "--"),
            ("Office 802.1X", 52, "WPA2 802.1X"), ("Neighbour: 5G", 30, "WPA2")]

    def __init__(self):
        super().__init__(port=0)
        self.saved = [("Home Wi-Fi", "uuid-home")]
        self.up = "uuid-home"

    def run(self, cmd, timeout=10):
        a = cmd[1:]
        if a[:3] == ["-t", "general", "permissions"]:
            return 0, "\n".join(f"{p}:yes" for p in NEED)
        if a[:4] == ["-t", "-f", "NAME,UUID,TYPE", "connection"]:
            rows = [(n, u) for n, u in self.saved if "--active" not in a or u == self.up]
            return 0, "\n".join(f"{n.replace(':', chr(92) + ':')}:{u}:802-11-wireless" for n, u in rows)
        if a[:4] == ["-e", "no", "-g", "802-11-wireless.ssid"]:
            return 0, next((n for n, u in self.saved if u == a[-1]), "") + "\n"
        if "list" in a:
            return 0, "\n".join(f"{'*' if any(n == s and u == self.up for s, u in self.saved) else ' '}:{n.replace(':', chr(92) + ':')}:{sig}:{sec}"
                                for n, sig, sec in self.NETS)
        if "connect" in a and "wifi" in a:
            ssid = a[a.index("connect") + 1]
            pw = a[a.index("password") + 1] if "password" in a else None
            net = next((n for n in self.NETS if n[0] == ssid), None)
            if net is None:
                return 10, f"Error: No network with SSID '{ssid}' found."
            if net[2] != "--" and pw != "grandparents":
                return 4, "Error: Connection activation failed: Secrets were required, but not provided."
            if all(n != ssid for n, _ in self.saved):
                self.saved.append((ssid, "uuid-" + ssid.lower().replace(" ", "-")))
            self.up = next(u for n, u in self.saved if n == ssid)
            return 0, f"Device 'wlan0' successfully activated with '{self.up}'."
        if a[-4:-2] == ["connection", "up"]:
            self.up = a[-1]
            return 0, "Connection successfully activated."
        return 0, ""

    def reachable(self, url, timeout=8):
        return True


_demo = {"host": None}


def host() -> doctor.Host:
    """The machine Command Center is running on; in demo mode a pretend one that is kept between taps."""
    from . import feeds
    if feeds.demo():
        if _demo["host"] is None:
            _demo["host"] = DemoHost()
        return _demo["host"]
    return doctor.Host()


def demo_reset() -> None:
    _demo["host"] = None
