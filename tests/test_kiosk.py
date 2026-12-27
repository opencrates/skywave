"""The kiosk: Chromium's profile is made safe after a power cut, the screen waits for the server, and the launcher
starts Chromium with the flag that lets the alarm ring."""
import json
import os
import stat
import subprocess
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from skywave_center import kiosk, server

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "apps" / "center" / "bin" / "skywave-kiosk"
SESSION = ROOT / "apps" / "center" / "bin" / "skywave-session"


def prefs(profile):
    return json.loads((profile / "Default" / "Preferences").read_text())


def test_a_fresh_profile_is_marked_clean(tmp_path):
    kiosk.prep(tmp_path / "p")
    assert prefs(tmp_path / "p")["profile"] == {"exit_type": "Normal", "exited_cleanly": True}


def test_a_crashed_session_is_marked_clean_and_other_settings_stay(tmp_path):
    d = tmp_path / "Default"
    d.mkdir()
    (d / "Preferences").write_text(json.dumps({"profile": {"exit_type": "Crashed", "exited_cleanly": False, "name": "x"},
                                               "other": [1]}))
    done = kiosk.prep(tmp_path)
    assert prefs(tmp_path) == {"profile": {"exit_type": "Normal", "exited_cleanly": True, "name": "x"}, "other": [1]}
    assert done == ["marked the last session as ended cleanly"]


def test_a_clean_profile_is_left_alone(tmp_path):
    kiosk.prep(tmp_path)
    before = (tmp_path / "Default" / "Preferences").stat().st_mtime_ns
    assert kiosk.prep(tmp_path) == []
    assert (tmp_path / "Default" / "Preferences").stat().st_mtime_ns == before


@pytest.mark.parametrize("junk", ["", "{", "[]", "null", "\x00\x00"])
def test_a_damaged_preferences_file_never_stops_the_kiosk(tmp_path, junk):
    (tmp_path / "Default").mkdir()
    (tmp_path / "Default" / "Preferences").write_text(junk)
    kiosk.prep(tmp_path)
    assert prefs(tmp_path)["profile"]["exit_type"] == "Normal"


def test_a_profile_key_that_is_not_an_object_is_replaced(tmp_path):
    (tmp_path / "Default").mkdir()
    (tmp_path / "Default" / "Preferences").write_text(json.dumps({"profile": "x"}))
    kiosk.prep(tmp_path)
    assert prefs(tmp_path)["profile"]["exit_type"] == "Normal"


def test_stale_locks_are_removed_even_when_they_point_nowhere(tmp_path):
    (tmp_path / "SingletonLock").symlink_to("somehost-4242")          # how Chromium writes it: a dangling symlink
    (tmp_path / "SingletonCookie").symlink_to("123456")
    (tmp_path / "SingletonSocket").write_text("")
    done = kiosk.prep(tmp_path)
    assert not any((tmp_path / n).is_symlink() or (tmp_path / n).exists() for n in kiosk.LOCKS)
    assert {"removed SingletonLock", "removed SingletonCookie", "removed SingletonSocket"} <= set(done)


def test_wait_returns_as_soon_as_the_server_answers():
    calls, naps = [], []
    answers = iter([False, False, True])
    assert kiosk.wait("u", 60, ask=lambda u: calls.append(u) or next(answers), sleep=naps.append, clock=lambda: 0)
    assert calls == ["u"] * 3 and naps == [1, 1]


def test_wait_gives_up_after_the_time_is_up():
    now = [0]
    def nap(s):
        now[0] += s
    assert not kiosk.wait("u", 5, ask=lambda u: False, sleep=nap, clock=lambda: now[0])
    assert now[0] == 5


def test_answers_is_true_only_for_a_healthy_status(monkeypatch):
    class R:
        def __init__(self, status, body):
            self.status, self.body = status, body
        def read(self, *a):
            return self.body
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    for status, body, want in [(200, b'{"ok": true}', True), (200, b'{"ok": false}', False), (200, b"<html>", False),
                               (200, b"[1]", False), (500, b'{"ok": true}', False)]:
        monkeypatch.setattr(kiosk.urllib.request, "urlopen", lambda *a, **k: R(status, body))
        assert kiosk.answers("http://x/") is want, (status, body)
    def refuse(*a, **k):
        raise ConnectionRefusedError()
    monkeypatch.setattr(kiosk.urllib.request, "urlopen", refuse)
    assert kiosk.answers("http://x/") is False


def test_answers_a_real_server():
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        assert kiosk.answers(f"http://127.0.0.1:{s.server_address[1]}/api/status")
    finally:
        s.shutdown()
        s.server_close()


def test_main_usage_and_commands(tmp_path, capsys):
    assert kiosk.main(["kiosk"]) == 2 and "usage" in capsys.readouterr().err
    assert kiosk.main(["kiosk", "prep", str(tmp_path)]) == 0 and "kiosk: marked" in capsys.readouterr().out
    assert kiosk.main(["kiosk", "wait", "http://127.0.0.1:9/api/status", "0"]) == 1


# ---- the watchdog: a browser that is open but shows nothing is stopped ----

def fake_proc(tmp_path, procs):
    root = tmp_path / "proc"
    root.mkdir()
    for pid, args in procs.items():
        (root / str(pid)).mkdir()
        (root / str(pid) / "cmdline").write_bytes(b"\0".join(a.encode() for a in args) + b"\0")
    (root / "self").mkdir()                                 # not a process number
    (root / "999").mkdir()                                  # went away: no cmdline to read
    return root


def test_the_kiosk_browser_is_the_main_chromium_process_of_this_profile(tmp_path):
    prof = tmp_path / "chromium"
    mine = f"--user-data-dir={prof}"
    root = fake_proc(tmp_path, {
        10: ["/usr/lib/chromium/chromium", mine, "--kiosk"],
        11: ["/usr/lib/chromium/chromium", "--type=renderer", mine, "--kiosk"],          # a helper of it (they carry the same flags)
        12: ["/usr/lib/chromium/chromium", f"--user-data-dir={tmp_path}/other", "--kiosk"],   # another profile
        13: ["/usr/bin/python3", mine],                                              # not a browser
        14: ["/usr/lib/chromium/chromium", mine],                                    # not the kiosk: a browser someone started by hand
        15: [],
    })
    assert kiosk.kiosk_pids(prof, root) == [10]


# What /proc/<pid>/cmdline held for the kiosk browser on the real Pi (Raspberry Pi OS, Chromium 156): Chromium rewrites its
# own command line, so it is ONE string with spaces and a single NUL at the end, not one NUL-separated word each.
REAL_PI_MAIN = ("/usr/lib/chromium/chromium --force-renderer-accessibility --enable-remote-extensions --show-component-extension-options "
                "--enable-gpu-rasterization --no-default-browser-check --disable-pings --media-router=0 --disable-dev-shm-usage "
                "--enable-remote-extensions --load-extension --use-angle=gles --user-data-dir=/home/skywave/.skywave/chromium --kiosk "
                "--noerrdialogs --disable-infobars --no-first-run --ozone-platform=wayland --autoplay-policy=no-user-gesture-required "
                "--disable-session-crashed-bubble --disable-features=Translate --password-store=basic --check-for-update-interval=31536000 "
                "--disable-pinch --overscroll-history-navigation=0 --log-level=3 http://localhost:8080/")
REAL_PI_ZYGOTE = ("/usr/lib/chromium/chromium --type=zygote --no-zygote-sandbox --log-level=3 --crashpad-handler-pid=0 --enable-crash-reporter=,built on "
                  "Debian GNU/Linux 13 (trixie) --noerrdialogs --user-data-dir=/home/skywave/.skywave/chromium --change-stack-guard-on-fork=enable")


def raw_proc(tmp_path, procs):
    """A pretend /proc where each cmdline is given as the exact bytes."""
    root = tmp_path / "rawproc"
    root.mkdir()
    for pid, raw in procs.items():
        (root / str(pid)).mkdir()
        (root / str(pid) / "cmdline").write_bytes(raw)
    return root


def test_the_kiosk_browser_is_found_from_the_command_line_the_real_pi_shows(tmp_path):
    prof = Path("/home/skywave/.skywave/chromium")
    root = raw_proc(tmp_path, {
        8388: REAL_PI_MAIN.encode() + b"\0",                                              # the kiosk: one string, one NUL at the end
        8420: REAL_PI_ZYGOTE.encode() + b"\0",                                            # a helper of it
        8455: b"/usr/lib/chromium/chrome_crashpad_handler --monitor-self --database=/home/skywave/.config/chromium/Crash Reports\0",
        8500: REAL_PI_MAIN.replace("/.skywave/chromium", "/.skywave/chromium.bad").encode() + b"\0",     # another profile that starts the same way
        8501: REAL_PI_MAIN.replace("--kiosk ", "").encode() + b"\0",                       # a browser started by hand, same profile
        8502: b"/bin/bash -c chromium --user-data-dir=/home/skywave/.skywave/chromium --kiosk\0",     # not a browser: a shell that mentions one
        8503: REAL_PI_MAIN.encode() + b"\0" * 40,                                          # padded with NULs, as a long title can leave it
    })
    assert kiosk.kiosk_pids(prof, root) == [8388, 8503]


def test_a_profile_folder_with_a_space_in_its_name_is_still_found(tmp_path):
    prof = tmp_path / "my profile" / "chromium"
    mine = f"--user-data-dir={prof}"
    root = raw_proc(tmp_path, {1: f"/usr/lib/chromium/chromium {mine} --kiosk\0".encode(),
                               2: f"/usr/lib/chromium/chromium {mine}x --kiosk\0".encode(),
                               3: "\0".join(["/usr/lib/chromium/chromium", mine, "--kiosk"]).encode() + b"\0"})
    assert kiosk.kiosk_pids(prof, root) == [1, 3]


def test_one_unreadable_or_odd_process_never_hides_the_browser(tmp_path):
    prof = Path("/home/skywave/.skywave/chromium")

    class Proc:                                                # the order /proc lists things in is not ours to choose
        def __init__(self, dirs):
            self.dirs = dirs

        def iterdir(self):
            return iter(self.dirs)
    root = raw_proc(tmp_path, {1: b"", 5: REAL_PI_MAIN.encode() + b"\0", 6: b"/usr/lib/chromium/chromium \xff\xfe --user-data-dir=/x\0",
                               7: b"/usr/lib/chromium/chromium \xff " + REAL_PI_MAIN.split(" ", 1)[1].encode() + b"\0"})
    (root / "net").mkdir()
    (root / "42").mkdir()                                       # gone while we looked: no cmdline
    order = [root / "net", root / "42", root / "1", root / "6", root / "7", root / "5"]
    assert kiosk.kiosk_pids(prof, Proc(order)) == [5, 7]        # a command line that is not text is read anyway


def test_the_server_is_asked_at_its_own_address_and_not_for_long(monkeypatch):
    seen = []

    class R:
        def read(self, *a):
            return b'{"up": 5, "seen_ago": 3}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(kiosk.urllib.request, "urlopen", lambda url, **k: seen.append((url, k)) or R())
    kiosk.asked("http://localhost:8080/")
    kiosk.asked("http://localhost:8080")
    assert seen == [("http://localhost:8080/api/watch", {"timeout": 3})] * 2


def test_the_watchdog_hands_each_helper_the_right_thing():
    got = {"pids": [], "ask": [], "logs": []}
    kiosk.watch(Path("/p/chromium"), "http://localhost:8080/", ask=lambda u: got["ask"].append(u), pids=lambda p: got["pids"].append(p) or [],
                stop=lambda p: None, sleep=lambda s: None, clock=lambda: 0, log=lambda *a, **k: got["logs"].append(k), rounds=1)
    assert got["pids"] == [Path("/p/chromium")] and got["ask"] == ["http://localhost:8080/"]


def test_a_browser_that_survives_being_stopped_is_stopped_again_only_after_another_full_wait():
    silent = {"up": 5000, "seen_ago": None}
    stopped, lines = run_watch([silent] * 30, [[7]] * 30)       # 30 looks, 20 seconds apart, and pid 7 never goes away
    assert len(stopped) == 3                                    # after 160 s, 340 s and 520 s: not every look
    assert len(lines) == 3 and all("no sign of life" in line for line in lines)


def test_what_the_watchdog_says_is_flushed_at_once_so_the_log_shows_it():
    flags = []
    kiosk.watch("p", "u", ask=lambda u: {"up": 5000, "seen_ago": None}, pids=lambda p: [1], stop=lambda p: None, sleep=lambda s: None,
                clock=iter(range(0, 10000, 200)).__next__, log=lambda *a, **k: flags.append(k.get("flush")), rounds=2)
    assert flags == [True]                                      # one stop (the first look sets the start time)

    def boom(_):
        raise RuntimeError("no")
    flags.clear()
    kiosk.watch("p", "u", ask=boom, pids=lambda p: [1], stop=lambda p: None, sleep=lambda s: None, clock=lambda: 0,
                log=lambda *a, **k: flags.append(k.get("flush")), rounds=2)
    assert flags == [True, True]


def test_the_usage_line_says_what_the_commands_are(capsys):
    assert kiosk.main(["kiosk", "nope"]) == 2
    err = capsys.readouterr().err
    assert err == "usage: python -m skywave_center.kiosk prep <profile folder> | wait <url> <seconds> | watch <profile folder> <url>\n"


@pytest.mark.parametrize("seen, open_for, want", [
    ({"up": 500, "seen_ago": None}, 200, True),            # open, server up, no screen has ever checked in
    ({"up": 500, "seen_ago": 150}, 150, True),             # the boundary: exactly the limit
    ({"up": 500, "seen_ago": 149}, 500, False),
    ({"up": 500, "seen_ago": 30}, 500, False),             # a healthy screen checked in half a minute ago
    ({"up": 500, "seen_ago": None}, 149, False),           # the browser only just opened: its page is still loading
    ({"up": 149, "seen_ago": None}, 500, False),           # the server only just restarted: pages need time to check in
    ({"up": 150, "seen_ago": None}, 150, True),
    (None, 500, False),                                    # no answer from the server: the browser is not to blame
])
def test_when_the_browser_counts_as_stuck(seen, open_for, want):
    assert kiosk.stuck(seen, open_for) is want


def test_asking_the_server_how_long_since_a_screen_checked_in():
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_address[1]}/"
    try:
        server._seen["at"] = None
        assert kiosk.asked(url)["seen_ago"] is None and kiosk.asked(url)["up"] >= 0
        urllib.request.urlopen(url + "api/alive").read()
        assert kiosk.asked(url)["seen_ago"] == 0
        assert kiosk.asked(url + "api/status") is None                       # a wrong address is no answer
    finally:
        s.shutdown()
        s.server_close()
    assert kiosk.asked(url) is None


def test_a_strange_answer_is_no_answer(monkeypatch):
    class R:
        def __init__(self, body):
            self.body = body
        def read(self, *a):
            return self.body
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    for body in [b"[]", b"{}", b'{"up": "5", "seen_ago": null}', b'{"up": 5, "seen_ago": "1"}', b"x", b"null"]:
        monkeypatch.setattr(kiosk.urllib.request, "urlopen", lambda *a, **k: R(body))
        assert kiosk.asked("http://x/") is None, body
    monkeypatch.setattr(kiosk.urllib.request, "urlopen", lambda *a, **k: R(b'{"up": 5, "seen_ago": 3}'))
    assert kiosk.asked("http://x/") == {"up": 5, "seen_ago": 3}


def run_watch(seen_by_round, pids_by_round, **kw):
    """Run the watchdog for a few rounds with a pretend clock that moves POLL seconds a round."""
    now, stopped, lines = [0], [], []
    seen, running = iter(seen_by_round), iter(pids_by_round)
    kiosk.watch("p", "http://x/", ask=lambda u: next(seen), pids=lambda p: next(running), stop=stopped.append,
                sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0],
                log=lambda *a, **k: lines.append(a[0]), rounds=len(seen_by_round), **kw)
    return stopped, lines


def test_a_browser_that_never_checks_in_is_stopped_once_and_then_given_time():
    silent = {"up": 1000, "seen_ago": None}
    n = 12                                                      # 12 rounds of 20 seconds
    stopped, lines = run_watch([silent] * n, [[7]] * 9 + [[8]] * 3)
    assert stopped == [7]                                       # pid 7 after 160 s open (the 9th look); pid 8 is new, so left alone
    assert len(lines) == 1 and "pid 7" in lines[0]


def test_a_healthy_screen_is_left_alone():
    stopped, lines = run_watch([{"up": 1000, "seen_ago": 5}] * 20, [[7]] * 20)
    assert stopped == [] and lines == []


def test_nothing_is_stopped_while_the_server_is_silent_or_the_browser_is_not_running():
    assert run_watch([None] * 20, [[7]] * 20)[0] == []
    assert run_watch([{"up": 1000, "seen_ago": None}] * 20, [[]] * 20)[0] == []


def test_the_watchdog_survives_its_own_errors():
    def boom(_):
        raise RuntimeError("no")
    now = [0]
    lines = []
    kiosk.watch("p", "u", ask=boom, pids=lambda p: [1], stop=lambda p: None, sleep=lambda s: None, clock=lambda: 0,
                log=lambda *a, **k: lines.append(a[0]), rounds=3)
    assert len(lines) == 3 and "RuntimeError" in lines[0]


def test_stopping_asks_politely_then_insists():
    sent, naps = [], []
    kiosk.stop(5, kill=lambda p, sig: sent.append((p, sig)), sleep=naps.append, alive=lambda p: True)
    assert sent == [(5, kiosk.signal.SIGTERM), (5, kiosk.signal.SIGKILL)] and naps == [1] * 10
    sent.clear(), naps.clear()
    gone = iter([True, True, False])
    kiosk.stop(5, kill=lambda p, sig: sent.append((p, sig)), sleep=naps.append, alive=lambda p: p == 5 and next(gone))   # it asks about this pid
    assert sent == [(5, kiosk.signal.SIGTERM)] and naps == [1, 1, 1]


def test_stopping_a_browser_that_is_already_gone_is_fine():
    def gone(p, sig):
        raise ProcessLookupError()
    kiosk.stop(5, kill=gone, sleep=lambda s: None)


def test_main_runs_the_watch(monkeypatch):
    got = []
    monkeypatch.setattr(kiosk, "watch", lambda *a: got.append(a))
    assert kiosk.main(["kiosk", "watch", "/p", "http://x/"]) == 0 and got == [(Path("/p"), "http://x/")]


def test_the_session_starts_the_watchdog_on_the_kiosk_profile():
    text = (ROOT / "apps" / "center" / "bin" / "skywave-session").read_text() if SESSION.exists() else None
    if text is None:
        pytest.skip("mutation testing stages the app without its bin folder")
    assert '-m skywave_center.kiosk watch "$PROFILE" ' in text
    assert 'PROFILE="${SKYWAVE_DATA:-$HOME/.skywave}/chromium"' in text and 'PROFILE="$DATA/chromium"' in (SCRIPT.read_text())


# ---- the launcher script itself, with a pretend Chromium that writes down how it was started ----

def fake_chromium(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "chromium"
    exe.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/args.txt"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    return bin_dir


needs_script = pytest.mark.skipif(not SCRIPT.exists(), reason="mutation testing stages the app without its bin folder")


@needs_script
def test_the_launcher_starts_chromium_full_screen_with_the_alarm_flag(tmp_path):
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    port = s.server_address[1]
    try:
        env = {**os.environ, "HOME": str(tmp_path), "SKYWAVE_PORT": str(port), "SKYWAVE_PYTHON": sys.executable,
               "SKYWAVE_DATA": str(tmp_path / "data"), "PATH": f"{fake_chromium(tmp_path)}:{os.environ['PATH']}"}
        p = subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
    finally:
        s.shutdown()
        s.server_close()
    assert p.returncode == 0, p.stderr
    args = (tmp_path / "args.txt").read_text().split("\n")
    assert "--kiosk" in args and "--autoplay-policy=no-user-gesture-required" in args
    assert f"http://localhost:{port}/" in args and f"--user-data-dir={tmp_path}/data/chromium" in args
    assert "--noerrdialogs" in args and "--disable-session-crashed-bubble" in args
    assert prefs(tmp_path / "data" / "chromium")["profile"]["exit_type"] == "Normal"     # tidied before it started


def quick_script(tmp_path):
    """The launcher with its three-minute wait cut to nothing and its folder fixed, so it can run from a temp folder."""
    text = SCRIPT.read_text().replace(" 180 ", " 0 ")
    quick = tmp_path / "kiosk.sh"
    quick.write_text(text.replace('HERE=$(dirname "$(readlink -f "$0")")', f'HERE="{SCRIPT.parent}"'))
    return quick


@needs_script
def test_the_launcher_opens_no_window_until_the_server_answers_and_says_so(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path), "SKYWAVE_PORT": "9", "SKYWAVE_PYTHON": sys.executable,
           "SKYWAVE_DATA": str(tmp_path / "data"), "PATH": f"{fake_chromium(tmp_path)}:{os.environ['PATH']}"}
    p = subprocess.run(["sh", str(quick_script(tmp_path))], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 1 and "did not answer" in p.stderr
    assert not (tmp_path / "args.txt").exists()          # an error page would sit there for good: the session tries again


@needs_script
def test_the_launcher_leaves_a_running_kiosk_alone_and_says_so_with_exit_code_75(tmp_path):
    import shutil
    if not shutil.which("flock"):
        pytest.skip("flock is part of util-linux on the Pi")
    (tmp_path / "data").mkdir()
    holder = subprocess.Popen(["flock", "-n", str(tmp_path / "data" / "kiosk.lock"), "sleep", "20"])
    try:
        env = {**os.environ, "HOME": str(tmp_path), "SKYWAVE_PORT": "9", "SKYWAVE_PYTHON": sys.executable,
               "SKYWAVE_DATA": str(tmp_path / "data"), "PATH": f"{fake_chromium(tmp_path)}:{os.environ['PATH']}"}
        import time
        time.sleep(0.5)
        p = subprocess.run(["sh", str(quick_script(tmp_path))], env=env, capture_output=True, text=True, timeout=60)
    finally:
        holder.kill()
    assert p.returncode == 75 and "already running" in p.stderr and not (tmp_path / "args.txt").exists()
    assert not (tmp_path / "data" / "chromium").exists()                    # and did not touch the running one's profile


@needs_script
def test_the_launcher_turns_off_pinch_zoom_and_swipe_back_and_quiets_chromium():
    text = SCRIPT.read_text()
    for flag in ("--disable-pinch", "--overscroll-history-navigation=0", "--log-level=3"):
        assert flag in text


def test_the_browsers_saved_copies_of_the_screen_are_cleared_at_every_start(tmp_path):
    for name in ("Default/Cache", "Default/Code Cache", "GrShaderCache", "ShaderCache"):
        (tmp_path / name).mkdir(parents=True)
        (tmp_path / name / "old.bin").write_text("yesterday's screen")
    (tmp_path / "Default" / "Local Storage").mkdir()
    (tmp_path / "Default" / "Local Storage" / "keep").write_text("flip")
    done = kiosk.prep(tmp_path)
    assert {f"cleared {n}" for n in kiosk.CACHES} <= set(done)
    assert not any((tmp_path / n).exists() for n in kiosk.CACHES)
    assert (tmp_path / "Default" / "Local Storage" / "keep").exists()            # the rest of the profile stays
