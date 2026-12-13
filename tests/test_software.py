"""The grown-up's software steps (kit/software.yaml): what they tell a family to type and expect must be what the
installer, the bundle and the app really do, and the page must be where a grown-up looks."""
import importlib.util
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SW = yaml.safe_load((ROOT / "kit/software.yaml").read_text())
INSTALLER = (ROOT / "deploy/install.sh").read_text()


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build_site, mb = _load("build_site"), _load("make_bundle")


def commands():
    return [c for st in SW["steps"] for c in st.get("commands", [])]


def test_steps_are_numbered_in_order_and_complete():
    ids = [st["id"] for st in SW["steps"]]
    assert ids == [f"sw-s{i:02d}" for i in range(1, len(ids) + 1)]
    for st in SW["steps"]:
        assert st["title"] and st["text"] and st["check"], st["id"]
    assert SW["status"] in ("draft", "ready") and SW["before_mission"] == 1
    assert SW["status"] == "draft" or not any(st.get("verify") for st in SW["steps"]), "a ready page has nothing left to verify"


def test_the_install_line_runs_the_installer_from_where_the_bundle_is_copied():
    # the bundle is copied onto bootfs, which Raspberry Pi OS mounts at /boot/firmware; the folder keeps its name
    assert "sudo bash /boot/firmware/skywave-bundle/install.sh" in commands()
    assert '"dist" / "skywave-bundle"' in (ROOT / "tools/make_bundle.py").read_text()         # the folder the zip holds
    assert 'BUNDLE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"' in INSTALLER       # runs from wherever it sits
    assert "bootfs" in next(st["text"] for st in SW["steps"] if st["id"] == "sw-s05")


def test_the_hostname_set_in_imager_is_the_one_every_command_uses():
    hostname = re.search(r"Hostname (\w+)", next(st["text"] for st in SW["steps"] if st["id"] == "sw-s04"))[1]
    ssh = [c for c in commands() if c.startswith("ssh ")]
    assert ssh and all(c.endswith(f"@{hostname}.local") for c in ssh)
    for t in SW["troubles"]:
        for name in re.findall(r"(\w+)\.local", t["problem"] + t["fix"]):
            assert name == hostname, t["problem"]


def test_what_the_steps_say_the_installer_prints_is_what_it_prints():
    check = next(st["check"] for st in SW["steps"] if st["id"] == "sw-s07")
    assert "Done" in check and 'say "Done"' in INSTALLER
    assert "Restarting in 10 seconds" in check and "Restarting in 10 seconds" in INSTALLER and "sleep 10" in INSTALLER
    troubles = {t["problem"]: t["fix"] for t in SW["troubles"]}
    assert "a file in the bundle is damaged or missing" in INSTALLER
    assert any("damaged or missing" in p for p in troubles)
    assert "chromium is not installed" in INSTALLER and any("Chromium isn't installed" in p for p in troubles)


def test_the_folder_check_names_files_the_bundle_really_has():
    check = next(st["check"] for st in SW["steps"] if st["id"] == "sw-s01")
    for name in re.findall(r"[\w-]+\.(?:sh|txt)", check):
        assert name in mb.BUNDLE_ENTRIES, name


def test_every_command_the_page_names_exists():
    text = " ".join([SW["build_day"]] + [t["fix"] for t in SW["troubles"]])
    doctor = (ROOT / "apps/center/skywave_center/doctor.py").read_text()
    assert "skywave-doctor --report" in text and "--report" in doctor
    assert "skywave-doctor --beep" in text and "--beep" in doctor
    assert "skywave-speaker pair" in text and (ROOT / "apps/center/bin/skywave-speaker").exists()
    assert "Turn screen around" in text and "Turn screen around" in (ROOT / "apps/center/ui/index.html").read_text()


def test_the_report_is_shared_only_after_a_grown_up_reads_it():
    """The redactor takes out what it can (network and Bluetooth addresses, the login's home folder), but a report
    can still hold something personal, so the page never promises it's clean and asks for a read first."""
    import sys
    sys.path.insert(0, str(ROOT / "apps/center"))
    from skywave_center.doctor import redact
    out = redact("ip 192.168.1.20 speaker AA:BB:CC:DD:EE:FF at /home/grownup/x")
    assert "192.168.1.20" not in out and "AA:BB:CC:DD:EE:FF" not in out and "grownup" not in out
    fix = next(t["fix"] for t in SW["troubles"] if "--report" in t["fix"])
    assert "tries to leave out" in fix and "Read it before you share it" in fix
    assert "leaves out" not in fix.replace("tries to leave out", "")


def test_the_download_comes_before_the_card_is_erased():
    ids = [st["id"] for st in SW["steps"]]
    download = next(st["id"] for st in SW["steps"] if "skywave-bundle" in st["text"] and "download" in st["text"].lower())
    erase = next(st["id"] for st in SW["steps"] if "erase the card" in st["text"])
    assert ids.index(download) < ids.index(erase)


def test_bluetooth_pairing_names_the_speaker():
    # bare `skywave-speaker pair` only lists what it hears (speaker.choose), so the page must go on to --name
    assert "skywave-speaker pair --name" in SW["build_day"]
    speaker = (ROOT / "apps/center/skywave_center/speaker.py").read_text()
    assert "Run again with --name WORDS or --mac ADDRESS" in speaker


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist")
    build_site.build(out)
    return out


def test_the_page_has_every_step_command_and_trouble(site):
    html = (site / "guide/software.html").read_text()
    for st in SW["steps"]:
        assert f'id="{st["id"]}"' in html and build_site.e(st["title"]) in html
    for c in commands():
        assert f'<pre class="cmd">{build_site.e(c)}</pre>' in html
    for t in SW["troubles"]:
        assert build_site.e(t["problem"]) in html
    assert "Draft: help us test it" in html
    assert html.count("To verify:") == sum(1 for st in SW["steps"] if st.get("verify"))
    assert len(re.findall(r'href="https://github.com/opencrates/skywave/issues/new\?', html)) == 2 * len(SW["steps"])


@pytest.mark.parametrize("page,href", [("crate.html", "guide/software.html"), ("index.html", "guide/software.html"),
                                       ("guide/index.html", "software.html"), ("guide/m01.html", "software.html")])
def test_a_grown_up_finds_the_page_from_where_they_look(site, page, href):
    assert f'href="{href}"' in (site / page).read_text()


def test_only_the_mission_it_comes_before_links_to_it(site):
    for p in (site / "guide").glob("m[0-9][0-9].html"):
        assert ('href="software.html"' in p.read_text()) == (p.name == f"m{SW['before_mission']:02d}.html"), p.name


def test_nothing_still_says_the_installer_is_being_built(site):
    for page in ("crate.html", "index.html", "guide/m01.html"):
        assert "installer is still being built" not in (site / page).read_text(), page
        assert "installer that adds Skywave on top and keeps it up to date is being built" not in (site / page).read_text()


def test_start_here_is_the_page_as_plain_text():
    text = mb.start_here()
    assert mb.PAGE.endswith("/guide/software.html") and mb.PAGE in text
    for i, st in enumerate(SW["steps"], 1):
        assert f"{i}. {st['title']}" in text
    for c in commands():
        assert f"       {c}\n" in text
    for st in SW["steps"]:
        if st.get("verify"):
            assert "Not confirmed yet: " + " ".join(st["verify"].split())[:40] in " ".join(text.split())
    assert ("A draft" in text) == (SW["status"] != "ready")
    assert all(len(line) <= 100 for line in text.splitlines())
    assert "Wi-\n" not in text                               # never broken at a hyphen
