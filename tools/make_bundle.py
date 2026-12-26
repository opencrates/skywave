"""Build the `skywave-bundle` folder: everything the installer needs, so loading a Pi does not depend on the internet
(except for Chromium, which comes from the Raspberry Pi OS repositories).

    uv run python tools/make_bundle.py                       # writes dist/skywave-bundle/
    uv run python tools/make_bundle.py --out /Volumes/bootfs/skywave-bundle

    skywave-bundle/
      install.sh               the installer (deploy/install.sh)
      START-HERE.txt           the steps, from kit/software.yaml (the same as guide/software.html)
      SHA256SUMS               every other file, checked by the installer before it does anything
      release/skywave-<version>.tar.gz   the app, the kit and the service file (git's own list of files: no private data)
      wheels/*.whl             the Python packages, built for 64-bit Raspberry Pi OS (aarch64, Python 3.13)
      data/de421.bsp           the JPL ephemeris Command Center needs (about 17 MB)
      data/zcta.txt            the Census ZIP-code table (about 7 MB)

The release folder is the checkout's files that git tracks (or would track), so `.data/`, `.private-words` and
caches never go in. The tarball is reproducible: the same files give the same bytes.
"""
import argparse
import gzip
import hashlib
import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = ("apps/center", "kit", "deploy/systemd", "deploy/polkit", "deploy/release-signers", "deploy/recover.sh", "LICENSE", "LICENSE-content")
EXCLUDE_PARTS = {"__pycache__", ".pytest_cache"}
PI_PLATFORMS = ("manylinux_2_28_aarch64", "manylinux_2_17_aarch64", "manylinux2014_aarch64")
ZCTA_URL = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_zcta_national.zip"
DE421_URL = "https://naif.jpl.nasa.gov/pub/naif/generic_kernels/spk/planets/a_old_versions/de421.bsp"
# Two byte-for-byte different files of the same DE421 data (Moon, Mars and Sun positions agree to the last bit):
# the copy Skyfield downloaded in Nov 2026, and the one NAIF serves now. Anything else is refused.
DE421_SHA256 = {"a20a7139da04cbc462454634918e9a9ca69127044e2cc9d4f9c16e238d2deedc",
                "08b20db2ae22488650641c5a9033e5bfda4b1c4b440cfeaf20f621cfa18ecdb3"}


def git(*args: str, root: Path = ROOT) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def release_files(root: Path = ROOT, untracked: bool = False) -> list[str]:
    """The files that belong in the release, sorted: the ones git tracks. A file git does not know yet is refused
    (a stray file must never ride along), unless `untracked` says to take those too."""
    tracked = git("ls-files", "--cached", "-z", "--", *INCLUDE, root=root)
    new = git("ls-files", "--others", "--exclude-standard", "-z", "--", *INCLUDE, root=root)
    strays = sorted(f for f in new.split("\0") if f and not EXCLUDE_PARTS & set(Path(f).parts))
    if strays and not untracked:
        raise SystemExit("git does not track these files, so they are not in the release (commit them, or add "
                         "--allow-untracked):\n  " + "\n  ".join(strays))
    names = {f for f in tracked.split("\0") if f} | set(strays)
    files = sorted(f for f in names if not EXCLUDE_PARTS & set(Path(f).parts))
    real_root = root.resolve()
    # a link in the file itself (even one that points nowhere) or in any folder above it would ship what it points at
    links = [f for f in files if (root / f).is_symlink() or (root / f).resolve() != real_root / f]
    if links:
        raise SystemExit("symbolic links cannot go in the release (they would ship the file they point at):\n  " + "\n  ".join(links))
    return [f for f in files if (root / f).exists()]


def content_hash(files: list[str], root: Path = ROOT) -> str:
    h = hashlib.sha256()
    for f in files:
        h.update(f.encode() + b"\0" + (root / f).read_bytes() + b"\0")
    return h.hexdigest()


def version(root: Path = ROOT, files: list[str] | None = None) -> str:
    """0.1.0-<short commit>; when the files going into the release differ from that commit, -dirty and a short
    fingerprint of them, so two different builds never share a name (and a re-run never skips the newer one)."""
    base = "0.1.0"
    for line in (root / "pyproject.toml").read_text().splitlines():
        if line.startswith("version"):
            base = line.split("=")[1].strip().strip('"')
    sha = git("rev-parse", "--short=7", "HEAD", root=root).strip()
    dirty = git("status", "--porcelain", "--", *INCLUDE, root=root).strip()
    if not dirty:
        return f"{base}-{sha}"
    return f"{base}-{sha}-dirty{content_hash(files if files is not None else release_files(root, untracked=True), root)[:6]}"


def release_time(files: list[str], root: Path = ROOT) -> int:
    """The date every file in the release carries: the commit's, or for a build with uncommitted changes the newest
    file's. Never a constant: the touchscreen's browser asks "changed since?" by date, so a new release must be newer."""
    dirty = git("status", "--porcelain", "--", *INCLUDE, root=root).strip()
    if not dirty:
        return int(git("log", "-1", "--format=%ct", root=root).strip())
    return int(max((root / f).stat().st_mtime for f in files))


def build_number(root: Path = ROOT) -> int:
    """How many commits are behind this one: what the updater compares, so a later commit is always a newer build."""
    if git("rev-parse", "--is-shallow-repository", root=root).strip() == "true":
        raise SystemExit("this is a shallow clone, so the build number would be wrong: git fetch --unshallow")
    return int(git("rev-list", "--count", "HEAD", root=root).strip())


def make_tar(path: Path, files: list[str], ver: str, root: Path = ROOT, mtime: int = 0, build: int = 0) -> None:
    """A gzip tar with fixed owners and one date, so the same files always make the same bytes."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        def add(name: str, data: bytes, mode: int):
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), mode, mtime
            tar.addfile(info, io.BytesIO(data))
        add("VERSION", (ver + "\n").encode(), 0o644)
        add("BUILD", f"{build}\n".encode(), 0o644)
        for f in files:
            src = root / f
            add(f, src.read_bytes(), 0o755 if src.stat().st_mode & 0o111 else 0o644)
    with open(path, "wb") as out, gzip.GzipFile(fileobj=out, mode="wb", mtime=0, filename="") as gz:
        gz.write(raw.getvalue())


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_sums(folder: Path) -> list[str]:
    names = sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    (folder / "SHA256SUMS").write_text("".join(f"{sha256(folder / n)}  {n}\n" for n in names))
    return names


def get_ephemeris(dest: Path, cache: Path) -> None:
    src = cache / "skyfield" / "de421.bsp"
    if not src.exists():
        src.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(DE421_URL, timeout=120) as r:
            src.write_bytes(r.read())
    if hashlib.sha256(src.read_bytes()).hexdigest() not in DE421_SHA256:
        raise SystemExit(f"{src} is not a known copy of the JPL DE421 ephemeris (damaged, or a new file: check it, then add its SHA-256)")
    shutil.copy2(src, dest)


def get_zip_table(dest: Path, cache: Path) -> None:
    src = cache / "zcta.txt"
    if not src.exists():
        with urllib.request.urlopen(ZCTA_URL, timeout=120) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read()))
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_bytes(z.read(next(n for n in z.namelist() if n.endswith(".txt"))))
    lines = src.read_text().splitlines()
    if not lines[0].startswith("GEOID") or "INTPTLAT" not in lines[0] or len(lines) < 30_000:
        raise SystemExit(f"{src} is not the Census ZIP-code table")
    shutil.copy2(src, dest)


def get_wheels(dest: Path, python_version: str) -> None:
    """Download the Python packages as wheels for the Pi (aarch64, cp313), pinned to what uv.lock says."""
    req = subprocess.run(["uv", "export", "--no-dev", "--no-hashes", "--frozen", "--no-emit-project"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    with tempfile.TemporaryDirectory() as d:
        reqs = Path(d) / "requirements.txt"
        reqs.write_text(req)
        cmd = ["uvx", "pip", "download", "-q", "-r", str(reqs), "-d", str(dest), "--only-binary=:all:",
               "--python-version", python_version, "--implementation", "cp"]
        for p in PI_PLATFORMS:
            cmd += ["--platform", p]
        subprocess.run(cmd, check=True)
    if not list(dest.glob("*.whl")):
        raise SystemExit("no wheels were downloaded")


PAGE = "https://opencrates.org/skywave/guide/software.html"


def start_here(root: Path = ROOT) -> str:
    """START-HERE.txt: the steps on guide/software.html, from the same kit/software.yaml, as plain text."""
    import textwrap

    import yaml
    sw = yaml.safe_load((root / "kit" / "software.yaml").read_text())
    wrap = lambda text, ind: textwrap.fill(" ".join(text.split()), 100, initial_indent=ind, subsequent_indent="   ", break_on_hyphens=False)
    out = [f"Skywave: {sw['title'].lower()}", f"The same steps, with pictures as they come: {PAGE}"]
    if sw["status"] != "ready":
        out.append(wrap("A draft: no family has followed these steps on their own yet, and lines marked "
                        "'Not confirmed yet' are unchecked.", ""))
    out += ["", "You need:"] + [wrap(x, " - ") for x in sw["you_need"]] + [""]
    for i, st in enumerate(sw["steps"], 1):
        out += [f"{i}. {st['title']}", wrap(st["text"], "   ")]
        out += [f"       {c}" for c in st.get("commands", [])]
        out.append(wrap("Check: " + st["check"], "   "))
        if st.get("verify"):
            out.append(wrap("Not confirmed yet: " + st["verify"], "   "))
        if st.get("link"):
            out.append("   " + st["link"])
        out.append("")
    out += ["On build day", wrap(sw["build_day"], "   "), "", "If something goes wrong"]
    for t in sw["troubles"]:
        out.append(wrap(f"{t['problem']}: {t['fix']}", " - "))
    return "\n".join(out) + "\n"




BUNDLE_ENTRIES = {"install.sh", "START-HERE.txt", "SHA256SUMS", "release", "wheels", "data"}


def check_out(out: Path) -> None:
    """Refuse to build over something that is not a bundle: `--out /Volumes/bootfs` must never empty a drive, and a
    bundle folder holding someone's own files is not ours to replace."""
    if not out.exists():
        return
    names = {p.name for p in out.iterdir() if not p.name.startswith(".")} if out.is_dir() else None   # Finder's droppings do not count
    if names is None or (names and not (names <= BUNDLE_ENTRIES and {"install.sh", "SHA256SUMS"} <= names)):
        raise SystemExit(f"{out} exists and is not a skywave-bundle folder: name a folder of its own, such as {out / 'skywave-bundle'}")


def build(out: Path, python_version: str = "3.13", wheels: bool = True, cache: Path | None = None, untracked: bool = False) -> Path:
    """Build in a folder of our own beside `out`, and only when it is whole swap it in: a failed build, or an
    interruption, never costs the last good bundle."""
    cache = cache or ROOT / ".data"
    out.parent.mkdir(parents=True, exist_ok=True)
    check_out(out)
    files = release_files(ROOT, untracked)
    ver = version(ROOT, files)
    stage = Path(tempfile.mkdtemp(prefix=".skywave-bundle-", dir=out.parent))
    try:
        for sub in ("release", "wheels", "data"):
            (stage / sub).mkdir()
        make_tar(stage / "release" / f"skywave-{ver}.tar.gz", files, ver, mtime=release_time(files), build=build_number())
        shutil.copy2(ROOT / "deploy" / "install.sh", stage / "install.sh")
        (stage / "START-HERE.txt").write_text(start_here())
        get_ephemeris(stage / "data" / "de421.bsp", cache)
        get_zip_table(stage / "data" / "zcta.txt", cache)
        if wheels:
            get_wheels(stage / "wheels", python_version)
        names = write_sums(stage)
        old = None
        if out.exists():                                  # the old bundle moves aside first, so `out` is never half-gone
            old = Path(tempfile.mkdtemp(prefix=".skywave-bundle-old-", dir=out.parent))
            out.rename(old / "bundle")
        stage.rename(out)
        if old:
            shutil.rmtree(old)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    print(f"bundle {ver}: {len(names)} files, {sum((out / n).stat().st_size for n in names) / 1e6:.0f} MB -> {out}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / "dist" / "skywave-bundle")
    ap.add_argument("--python-version", default="3.13", help="the Pi's Python (Raspberry Pi OS trixie has 3.13)")
    ap.add_argument("--allow-untracked", action="store_true", help="also take files git does not track yet")
    ap.add_argument("--no-wheels", action="store_true", help="leave out the Python packages (the installer then fetches them)")
    args = ap.parse_args(argv)
    build(args.out, args.python_version, wheels=not args.no_wheels, untracked=args.allow_untracked)
    return 0


if __name__ == "__main__":
    sys.exit(main())
