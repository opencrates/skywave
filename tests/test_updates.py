"""The grown-ups screen's "Check for updates": it reads what the updater wrote, asks for a look by leaving the file
`skywave-update --request` leaves, and in a demo answers from a pretend Pi without touching anything."""
import io
import json
import subprocess

import pytest

from skywave_center import config, update, updates
from tests.test_play import gu, post, srv  # noqa: F401 (a fixture)


@pytest.fixture
def real(monkeypatch, tmp_path):
    """The real Pi's side: a data folder, an install folder and a state folder of its own."""
    monkeypatch.delenv("SKYWAVE_DEMO")
    monkeypatch.setattr(updates, "looking", lambda: False)            # no systemd to ask here; the tests below say what it answers
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    root, state, etc = tmp_path / "opt", tmp_path / "state", tmp_path / "etc"
    (root / "current").mkdir(parents=True)
    (root / "current" / "BUILD").write_text("57\n")
    (root / "current" / ".healthy").write_text("")
    state.mkdir()
    etc.mkdir()
    return update.Host(root=root, state=state, etc=etc), tmp_path


def test_the_screen_shows_the_build_here_and_what_the_last_look_found(real):
    h, tmp = real
    assert updates.state(h) == {"build": 57, "channel": "stable", "checked": None, "result": None, "asking": False}
    (h.state / "update.json").write_text(json.dumps({"checked": "2026-12-26T21:51:38+00:00", "result": "up to date (build 57)"}))
    (h.etc / "channel").write_text("test\n")
    assert updates.state(h) == {"build": 57, "channel": "test", "checked": "2026-12-26T21:51:38+00:00", "result": "up to date (build 57)", "asking": False}


def test_a_note_that_is_not_text_is_not_shown(real):
    h, _ = real
    (h.state / "update.json").write_text(json.dumps({"checked": 5, "result": ["x"]}))
    assert updates.state(h)["checked"] is None and updates.state(h)["result"] is None
    (h.state / "update.json").write_text("not json")
    assert updates.state(h)["checked"] is None


def test_a_build_that_never_proved_healthy_is_shown_as_unknown(real):
    h, _ = real
    (h.root / "current" / ".healthy").unlink()
    assert updates.state(h)["build"] == 0


def test_asking_leaves_the_file_the_updater_looks_for_and_asking_twice_is_the_same(real):
    h, tmp = real
    assert not (tmp / "data").exists()
    got = updates.check()
    assert (tmp / "data" / "update-now").is_file() and got["asking"] is True
    assert updates.check()["asking"] is True and sorted(p.name for p in (tmp / "data").iterdir()) == ["update-now"]
    (tmp / "data" / "update-now").unlink()                       # the update service takes it away when it starts
    assert updates.state(h)["asking"] is False


def test_the_data_folder_is_made_with_the_folders_above_it_when_they_are_missing(real, monkeypatch):
    _, tmp = real
    monkeypatch.setattr(config, "DATA_DIR", tmp / "not" / "yet" / "data")
    assert updates.check()["asking"] is True and (tmp / "not" / "yet" / "data" / "update-now").is_file()


def test_it_is_the_same_file_skywave_update_request_leaves(real):
    config.DATA_DIR.mkdir(parents=True)
    assert update.main(["--request"], data_dir=config.DATA_DIR, out=io.StringIO()) == 0
    assert updates.flag().is_file()


def test_a_look_under_way_counts_as_asking_even_after_the_service_took_the_file_away(real, monkeypatch):
    h, tmp = real
    assert updates.state(h)["asking"] is False
    monkeypatch.setattr(updates, "looking", lambda: True)             # the update service is running: the file is gone, the look is not done
    assert not updates.flag().exists() and updates.state(h)["asking"] is True


def test_asking_answers_asking_even_if_the_service_has_already_taken_the_file(real, monkeypatch):
    monkeypatch.setattr(updates, "state", lambda h=None: {"build": 57, "asking": False})
    assert updates.check()["asking"] is True


@pytest.mark.parametrize("said,want", [("activating\n", True), ("active\n", True), ("reloading\n", True), ("inactive\n", False), ("failed\n", False), ("", False)])
def test_the_update_service_is_looking_when_systemd_says_it_is_running(monkeypatch, said, want):
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: seen.append((cmd, k)) or subprocess.CompletedProcess(cmd, 3, said, ""))
    assert updates.looking() is want
    assert seen == [(["systemctl", "is-active", "skywave-update.service"], {"capture_output": True, "text": True, "timeout": 5})]


@pytest.mark.parametrize("error", [FileNotFoundError("systemctl"), subprocess.TimeoutExpired("systemctl", 5)])
def test_without_systemd_only_the_file_counts(monkeypatch, error):
    def boom(*a, **k):
        raise error
    monkeypatch.setattr(subprocess, "run", boom)
    assert updates.looking() is False


def test_when_the_file_cannot_be_left_the_grown_up_is_told(real, monkeypatch, tmp_path):
    (tmp_path / "blocker").write_text("a file where the folder should be")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "blocker" / "data")
    code, out = updates.grownup({"do": "update-check"})
    assert code == 500 and out == {"error": "Command Center couldn't ask for a look. Try again."}


def test_the_grownup_answer_carries_the_state(real, monkeypatch):
    h, _ = real
    monkeypatch.setattr(update, "Host", lambda: h)
    code, out = updates.grownup({"do": "update"})
    assert code == 200 and out["ok"] is True and out["update"]["build"] == 57
    code, out = updates.grownup({"do": "update-check"})
    assert code == 200 and out["ok"] is True and out["update"]["asking"] is True


# ---------- the screen's route, in a demo ----------

def test_update_needs_the_grown_up_pin(srv, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    for do in ("update", "update-check"):
        assert post(srv, "/api/grownup", {"pin": "0000", "do": do})[0] == 403
    assert not (tmp_path / "data").exists()


def test_a_demo_answers_from_a_pretend_pi_and_leaves_no_file(srv, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    code, out = gu(srv, do="update")
    assert code == 200 and out["update"] == {"build": 56, "channel": "stable", "checked": None, "result": None, "asking": False}
    code, out = gu(srv, do="update-check")
    assert code == 200 and out["update"]["result"] == "up to date (build 56)" and out["update"]["checked"] and out["update"]["asking"] is False
    assert gu(srv, do="update")[1]["update"]["result"] == "up to date (build 56)"
    assert not (tmp_path / "data").exists()
    updates.demo_reset()
    assert gu(srv, do="update")[1]["update"] | {"x": 1} == {"build": 56, "channel": "stable", "checked": None, "result": None, "asking": False, "x": 1}
    updates.check()
    assert updates._demo["result"] is not None
    updates.demo_reset()
    assert updates._demo == {"checked": None, "result": None}
