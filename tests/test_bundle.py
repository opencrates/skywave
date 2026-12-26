"""The bundle builder and the installer's files: what goes on the card, and that it can be trusted when it gets there."""
import gzip
import hashlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_bundle", ROOT / "tools" / "make_bundle.py")
mb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mb)


def tar_names(path):
    with tarfile.open(path) as t:
        return {m.name: m for m in t.getmembers()}


def test_the_release_is_what_git_tracks_and_nothing_private():
    files = mb.release_files()
    assert "apps/center/bin/skywave-kiosk" in files and "kit/crate.yaml" in files and "deploy/systemd/skywave.service" in files
    assert "apps/center/ui/fonts/nunito-latin-wght-normal.woff2" in files
    for f in files:
        assert f.startswith(mb.INCLUDE) or f in mb.INCLUDE, f
        assert not {".data", "tests", "e2e", "node_modules", "__pycache__", ".git"} & set(Path(f).parts), f
    assert not any(f.endswith((".pyc", ".private-words", "settings.json", "skywave.db")) for f in files)
    assert not any("zcta" in f for f in files)         # the ZIP table travels in data/, checked on its own


def test_the_tarball_is_reproducible_and_keeps_scripts_runnable(tmp_path):
    files = mb.release_files()
    a, b = tmp_path / "a.tar.gz", tmp_path / "b.tar.gz"
    mb.make_tar(a, files, "9.9.9-test")
    mb.make_tar(b, files, "9.9.9-test")
    assert a.read_bytes() == b.read_bytes()
    members = tar_names(a)
    assert members["VERSION"].size == len("9.9.9-test\n")
    assert members["apps/center/bin/skywave-kiosk"].mode == 0o755 and members["kit/crate.yaml"].mode == 0o644
    assert {m.uid for m in members.values()} == {0} and {m.mtime for m in members.values()} == {0}
    assert all(not n.startswith("/") and ".." not in Path(n).parts for n in members)
    mb.make_tar(b, files, "9.9.10-test")
    assert a.read_bytes() != b.read_bytes()            # the version is inside


def test_the_checksum_file_lists_every_other_file_in_sha256sum_format(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "x.txt").write_text("one")
    (tmp_path / "sub" / "y.bin").write_bytes(b"two")
    names = mb.write_sums(tmp_path)
    assert names == ["sub/y.bin", "x.txt"]
    lines = (tmp_path / "SHA256SUMS").read_text().splitlines()
    assert lines == [f"{hashlib.sha256(b'two').hexdigest()}  sub/y.bin", f"{hashlib.sha256(b'one').hexdigest()}  x.txt"]
    mb.write_sums(tmp_path)                            # running again does not list the checksum file itself
    assert len((tmp_path / "SHA256SUMS").read_text().splitlines()) == 2


@pytest.mark.skipif(not shutil.which("sha256sum"), reason="GNU sha256sum is on the Pi, not on every test machine")
def test_the_installers_own_check_accepts_our_sums_and_catches_damage(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "f").write_text("hello")
    mb.write_sums(tmp_path)
    ok = subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=tmp_path)
    (tmp_path / "data" / "f").write_text("hellO")
    bad = subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=tmp_path, capture_output=True)
    assert ok.returncode == 0 and bad.returncode != 0


def test_the_ephemeris_must_be_a_known_copy(tmp_path, monkeypatch):
    cache, out = tmp_path / "cache", tmp_path / "de421.bsp"
    (cache / "skyfield").mkdir(parents=True)
    f = cache / "skyfield" / "de421.bsp"
    good = b"DAF/SPK" + b"\0" * 5000
    monkeypatch.setattr(mb, "DE421_SHA256", {hashlib.sha256(good).hexdigest()})
    f.write_bytes(good[:-1])                              # cut short: a download that stopped early
    with pytest.raises(SystemExit, match="not a known copy"):
        mb.get_ephemeris(out, cache)
    f.write_bytes(b"<html>not it</html>")
    with pytest.raises(SystemExit):
        mb.get_ephemeris(out, cache)
    f.write_bytes(good)
    mb.get_ephemeris(out, cache)
    assert out.read_bytes() == good


def test_both_pinned_ephemeris_hashes_are_sha256_and_the_url_is_the_archive():
    assert all(len(h) == 64 and set(h) <= set("0123456789abcdef") for h in mb.DE421_SHA256) and len(mb.DE421_SHA256) == 2
    assert mb.DE421_URL.endswith("/planets/a_old_versions/de421.bsp")          # /planets/de421.bsp is a 404


def test_the_zip_table_must_be_the_census_table(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "zcta.txt"
    cache.mkdir()
    f = cache / "zcta.txt"
    f.write_text("<html>error</html>\n" * 40_000)
    with pytest.raises(SystemExit):
        mb.get_zip_table(out, cache)
    f.write_text("GEOID\tINTPTLAT\tINTPTLONG\n00601\t1\t2\n")           # right header, far too few ZIP codes
    with pytest.raises(SystemExit):
        mb.get_zip_table(out, cache)
    f.write_text("GEOID\tALAND\tINTPTLAT\tINTPTLONG\n" + "64105\t1\t39.1\t-94.6\n" * 33_000)
    mb.get_zip_table(out, cache)
    assert out.read_text() == f.read_text()


def git_repo(path):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    run = lambda *a: subprocess.run(["git", *a], cwd=path, env=env, check=True, capture_output=True)
    run("init", "-q")
    (path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1.2.3"\n')
    (path / "kit").mkdir()
    (path / "kit" / "a.yaml").write_text("a: 1\n")
    (path / ".gitignore").write_text("kit/ignored.txt\n")
    run("add", "-A")
    run("commit", "-q", "-m", "c", "--no-gpg-sign")
    return run


def test_the_version_is_the_commit_and_says_dirty_when_the_files_differ(tmp_path):
    run = git_repo(tmp_path)
    sha = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    assert mb.version(tmp_path) == f"1.2.3-{sha}"
    (tmp_path / "README.md").write_text("not part of the release")
    assert mb.version(tmp_path) == f"1.2.3-{sha}"                       # only the release's own files count
    (tmp_path / "kit" / "a.yaml").write_text("a: 2\n")
    assert re.fullmatch(f"1.2.3-{sha}-dirty[0-9a-f]{{6}}", mb.version(tmp_path))


def test_the_wifi_permission_rule_is_in_the_release_the_installer_reads_it_from():
    assert "deploy/polkit/50-skywave-wifi.rules" in mb.release_files(ROOT, untracked=True)


def test_release_files_are_tracked_files_and_a_stray_one_is_refused(tmp_path):
    git_repo(tmp_path)
    assert mb.release_files(tmp_path) == ["kit/a.yaml"]
    (tmp_path / "kit" / "new.yaml").write_text("n: 1\n")
    (tmp_path / "kit" / "ignored.txt").write_text("x")
    (tmp_path / "kit" / "__pycache__").mkdir()
    (tmp_path / "kit" / "__pycache__" / "x.pyc").write_text("x")
    with pytest.raises(SystemExit, match="kit/new.yaml"):
        mb.release_files(tmp_path)
    assert mb.release_files(tmp_path, untracked=True) == ["kit/a.yaml", "kit/new.yaml"]       # not the ignored or cache files


def test_a_symbolic_link_is_refused_because_it_would_ship_what_it_points_at(tmp_path):
    run = git_repo(tmp_path)
    (tmp_path / "outside.txt").write_text("secret")
    (tmp_path / "kit" / "link.yaml").symlink_to(tmp_path / "outside.txt")
    run("add", "-A")
    with pytest.raises(SystemExit, match="symbolic links"):
        mb.release_files(tmp_path)


def test_a_dangling_link_and_a_link_in_a_folder_name_are_refused_too(tmp_path):
    run = git_repo(tmp_path)
    (tmp_path / "kit" / "dangling.yaml").symlink_to(tmp_path / "does-not-exist")
    run("add", "-A")
    with pytest.raises(SystemExit, match="symbolic links"):
        mb.release_files(tmp_path)
    run("rm", "-q", "--cached", "kit/dangling.yaml")
    (tmp_path / "kit" / "dangling.yaml").unlink()
    elsewhere = tmp_path.parent / (tmp_path.name + "-elsewhere")
    elsewhere.mkdir()
    (elsewhere / "b.yaml").write_text("b: 1\n")
    (tmp_path / "kit" / "sub").symlink_to(elsewhere)
    run("add", "-A")
    with pytest.raises(SystemExit, match="symbolic links"):
        mb.release_files(tmp_path)


def test_two_different_uncommitted_builds_get_different_names(tmp_path):
    git_repo(tmp_path)
    (tmp_path / "kit" / "a.yaml").write_text("a: 2\n")
    one = mb.version(tmp_path)
    (tmp_path / "kit" / "a.yaml").write_text("a: 3\n")
    two = mb.version(tmp_path)
    assert one != two and one.split("-dirty")[0] == two.split("-dirty")[0] and len(one.split("-dirty")[1]) == 6
    assert mb.version(tmp_path) == two                                  # the same files give the same name


def test_the_release_carries_a_new_date_for_every_new_commit_so_the_browser_notices(tmp_path):
    run = git_repo(tmp_path)
    first = mb.release_time(mb.release_files(tmp_path), tmp_path)
    assert first > 1_700_000_000                                        # a real date, never zero
    f = tmp_path / "kit" / "a.yaml"
    f.write_text("a: 2\n")
    os.utime(f, (first + 500, first + 500))
    assert mb.release_time(["kit/a.yaml"], tmp_path) == first + 500     # uncommitted: the newest file's date
    out = tmp_path / "t.tar.gz"
    mb.make_tar(out, ["kit/a.yaml"], "v", root=tmp_path, mtime=first + 500)
    assert {m.mtime for m in tar_names(out).values()} == {first + 500}


def test_an_existing_folder_is_only_built_over_when_it_is_a_bundle_or_empty(tmp_path):
    mb.check_out(tmp_path / "nothing-yet")
    mb.check_out(tmp_path)                                              # empty
    (tmp_path / "boot.img").write_text("x")
    with pytest.raises(SystemExit, match="not a skywave-bundle"):
        mb.check_out(tmp_path)                                          # --out /Volumes/bootfs must not empty a drive
    (tmp_path / "boot.img").unlink()
    for name in ("install.sh", "SHA256SUMS", "START-HERE.txt", ".DS_Store"):
        (tmp_path / name).write_text("")
    for d in ("release", "wheels", "data"):
        (tmp_path / d).mkdir()
    mb.check_out(tmp_path)                                              # a whole bundle (and Finder's dropping): fine to replace
    (tmp_path / "my-notes.txt").write_text("keep me")
    with pytest.raises(SystemExit, match="not a skywave-bundle"):
        mb.check_out(tmp_path)                                          # a bundle folder with someone's files in it is not replaced
    f = tmp_path.parent / "afile"
    f.write_text("x")
    with pytest.raises(SystemExit):
        mb.check_out(f)


def test_a_whole_bundle_builds_and_every_file_is_listed(tmp_path, monkeypatch):
    monkeypatch.setattr(mb, "get_ephemeris", lambda dest, cache: dest.write_bytes(b"DAF/SPK"))
    monkeypatch.setattr(mb, "get_zip_table", lambda dest, cache: dest.write_text("GEOID\\n"))
    monkeypatch.setattr(mb, "get_wheels", lambda dest, py: (dest / "pkg-1-py3-none-any.whl").write_bytes(b"w"))
    out = mb.build(tmp_path / "skywave-bundle", untracked=True)
    listed = [l.split("  ", 1)[1] for l in (out / "SHA256SUMS").read_text().splitlines()]
    assert sorted(listed) == sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    assert {"install.sh", "START-HERE.txt", "data/de421.bsp", "data/zcta.txt", "wheels/pkg-1-py3-none-any.whl"} <= set(listed)
    tars = list((out / "release").glob("skywave-*.tar.gz"))
    assert len(tars) == 1 and "VERSION" in tar_names(tars[0])
    with gzip.open(tars[0]) as g:
        assert tarfile.open(fileobj=io.BytesIO(g.read())).extractfile("VERSION").read().decode().strip() == tars[0].name[8:-7]


def test_start_here_names_the_commands_the_installer_really_has():
    text = mb.start_here()
    assert "install.sh" in text and "skywave-doctor" in text and "/boot/firmware/skywave-bundle" in text
    installer = (ROOT / "deploy" / "install.sh").read_text()
    assert "skywave-doctor" in installer and 'BUNDLE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"' in installer


# ---- the installer script itself ----

INSTALL = ROOT / "deploy" / "install.sh"


def test_the_installer_parses_and_helps_without_being_root():
    assert subprocess.run(["bash", "-n", str(INSTALL)]).returncode == 0
    h = subprocess.run(["bash", str(INSTALL), "--help"], capture_output=True, text=True)
    assert h.returncode == 0 and "--no-reboot" in h.stdout and "--uninstall" in h.stdout and "set -euo" not in h.stdout


@pytest.mark.skipif(os.getuid() == 0, reason="root would run it")
def test_the_installer_asks_for_sudo_and_rejects_unknown_options():
    p = subprocess.run(["bash", str(INSTALL)], capture_output=True, text=True)
    assert p.returncode == 1 and "run it with sudo" in p.stderr
    p = subprocess.run(["bash", str(INSTALL), "--nope"], capture_output=True, text=True)
    assert p.returncode == 1 and "unknown option --nope" in p.stderr


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck is installed in CI")
def test_every_shell_script_passes_shellcheck():
    scripts = [INSTALL, ROOT / "deploy" / "recover.sh", ROOT / "deploy" / "test" / "run.sh",
               *sorted((ROOT / "apps" / "center" / "bin").glob("skywave-*"))]
    p = subprocess.run(["shellcheck", "-x", *map(str, scripts)], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr


def test_the_service_file_has_the_fields_the_installer_fills_in_and_waits_for_nothing():
    text = (ROOT / "deploy" / "systemd" / "skywave.service").read_text()
    assert {"@USER@", "@ROOT@", "@DATA@"} <= {w for w in text.replace("=", " ").replace("/", " ").split() if w.startswith("@")}
    assert "Restart=always" in text and "StartLimitIntervalSec=0" in text          # never gives up after a burst of crashes
    assert "network-online" not in text and "time-sync" not in text         # the alarm must not wait for Wi-Fi or the clock
    for line in text.splitlines():
        assert not line.startswith("ExecStart=") or "skywave_center.server" in line


def test_the_scripts_are_executable_so_the_tarball_keeps_them_so():
    for f in (ROOT / "apps" / "center" / "bin").glob("skywave-*"):
        assert os.access(f, os.X_OK), f


def test_a_failed_build_leaves_the_last_good_bundle_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(mb, "get_ephemeris", lambda dest, cache: dest.write_bytes(b"DAF/SPK"))
    monkeypatch.setattr(mb, "get_zip_table", lambda dest, cache: dest.write_text("GEOID\n"))
    monkeypatch.setattr(mb, "get_wheels", lambda dest, py: (dest / "w.whl").write_bytes(b"w"))
    out = mb.build(tmp_path / "skywave-bundle", untracked=True)
    before = (out / "SHA256SUMS").read_text()
    monkeypatch.setattr(mb, "get_zip_table", lambda dest, cache: (_ for _ in ()).throw(SystemExit("no internet")))
    with pytest.raises(SystemExit):
        mb.build(out, untracked=True)
    assert (out / "SHA256SUMS").read_text() == before and (out / "install.sh").exists()
    assert not (tmp_path / "skywave-bundle.partial" / "SHA256SUMS").exists()


def test_building_never_touches_a_folder_it_did_not_make(tmp_path, monkeypatch):
    monkeypatch.setattr(mb, "get_ephemeris", lambda dest, cache: dest.write_bytes(b"DAF/SPK"))
    monkeypatch.setattr(mb, "get_zip_table", lambda dest, cache: dest.write_text("GEOID\n"))
    monkeypatch.setattr(mb, "get_wheels", lambda dest, py: (dest / "w.whl").write_bytes(b"w"))
    neighbour = tmp_path / "skywave-bundle.partial"                      # the name the old builder used for its staging folder
    neighbour.mkdir()
    (neighbour / "precious.txt").write_text("keep")
    out = mb.build(tmp_path / "skywave-bundle", untracked=True)
    assert (neighbour / "precious.txt").read_text() == "keep" and (out / "install.sh").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["skywave-bundle", "skywave-bundle.partial"]    # no staging left behind


def test_the_installer_installs_every_package_the_app_needs():
    """install.sh names the packages itself, so one added to pyproject.toml has to be added there too."""
    import re
    import tomllib
    root = Path(__file__).resolve().parents[1]
    needs = {re.match(r"[\w-]+", d)[0] for d in tomllib.loads((root / "pyproject.toml").read_text())["project"]["dependencies"]}
    pips = [line for line in (root / "deploy/install.sh").read_text().splitlines() if "/venv/bin/pip" in line and " install " in line]
    assert len(pips) == 2 and all(needs <= set(re.findall(r"[\w-]+", line)) for line in pips)
