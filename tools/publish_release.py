"""Publish a signed Skywave release, the kind a Pi updates itself to (apps/center/skywave_center/update.py).

    uv run python tools/publish_release.py                  # build and sign this commit; publish it as a pre-release
    uv run python tools/publish_release.py --promote 57     # give build 57 to families (the "stable" channel)

A new release is a pre-release, so only a Pi on the "test" channel takes it. Promote it once it has run there.

The signing key is a file outside the repo, ~/.config/skywave-release/key (or $SKYWAVE_RELEASE_KEY). Its public half
is deploy/release-signers, which the installer puts on each Pi. Whoever has the key can put software on every Pi, and
without it no Pi takes another update until it is installed again by hand: keep a safe copy, and never commit it.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "center"))
sys.path.insert(0, str(ROOT / "tools"))

import make_bundle                                  # noqa: E402
from skywave_center import update                   # noqa: E402

KEY = Path(os.environ.get("SKYWAVE_RELEASE_KEY", Path.home() / ".config" / "skywave-release" / "key"))


def sign(manifest: Path, key: Path) -> Path:
    sig = manifest.with_name(update.SIGNATURE)
    sig.unlink(missing_ok=True)
    subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", update.NAMESPACE, str(manifest)],
                   check=True, capture_output=True)
    return sig


def package(bundle: Path, out: Path, build: int, version: str, key: Path, signers: Path | None = None) -> list[Path]:
    """The three files of a release, from a built bundle folder. Checked the way a Pi will check them before they leave."""
    if not list((bundle / "wheels").glob("*.whl")):
        raise SystemExit("the bundle has no Python packages: build it without --no-wheels")
    out.mkdir(parents=True, exist_ok=True)
    archive = out / update.BUNDLE
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(bundle.rglob("*")):
            if f.is_file() and not f.name.startswith("."):
                z.write(f, f"skywave-bundle/{f.relative_to(bundle).as_posix()}")
    manifest = out / update.MANIFEST
    manifest.write_text(json.dumps({"build": build, "version": version, "size": archive.stat().st_size,
                                    "sha256": make_bundle.sha256(archive)}, indent=1) + "\n")
    sig = sign(manifest, key)
    host = update.Host(signers=signers or ROOT / "deploy" / "release-signers")
    if not update.signed_by_us(host, manifest.read_bytes(), sig.read_bytes()):
        raise SystemExit(f"{key} is not the key in deploy/release-signers: no Pi would accept this release")
    return [archive, manifest, sig]


def check_ready(root: Path = ROOT) -> str:
    """Only what is committed and pushed gets released. Returns the commit."""
    git = lambda *a: make_bundle.git(*a, root=root)
    if git("status", "--porcelain").strip():
        raise SystemExit("there are uncommitted changes: commit them first")
    if git("rev-parse", "--is-shallow-repository").strip() != "false":
        raise SystemExit("this is a shallow clone, so the build number would be wrong: git fetch --unshallow")
    git("fetch", "-q", "origin", "main")
    head = git("rev-parse", "HEAD").strip()
    if subprocess.run(["git", "merge-base", "--is-ancestor", head, "origin/main"], cwd=root).returncode != 0:
        raise SystemExit("this commit is not on origin/main: push it first")
    return head


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args, "--repo", update.REPO], check=True, capture_output=True, text=True).stdout


def check_tested(commit: str, run_gh=gh) -> None:
    """The Pi can tell that a new server answers, not that its screen still rings an alarm: CI's browser and installer
    tests are what vouch for that, so only a commit they passed is released."""
    runs = json.loads(run_gh("run", "list", "--commit", commit, "--workflow", "ci.yml", "--json", "conclusion"))
    if not any(r.get("conclusion") == "success" for r in runs):
        raise SystemExit("CI has not passed for this commit: wait for it, or fix what it found")


def publish(key: Path = KEY, run_gh=gh) -> int:
    if not key.is_file():
        raise SystemExit(f"no signing key at {key} (see the notes at the top of this file)")
    head = check_ready()
    check_tested(head, run_gh)
    build = make_bundle.build_number()
    dist = ROOT / "dist" / "release"
    shutil.rmtree(dist, ignore_errors=True)
    bundle = make_bundle.build(dist / "skywave-bundle")
    version = make_bundle.version()
    files = package(bundle, dist, build, version, key)
    run_gh("release", "create", f"build-{build}", *map(str, files), "--target", head, "--prerelease",
           "--title", f"Skywave build {build} ({version})",
           "--notes", "A test build: only a Pi on the test channel installs it. skywave-bundle.zip is also the "
                      "offline installer (see the Software steps).")
    return build


def promote(build: int, run_gh=gh) -> None:
    run_gh("release", "edit", f"build-{build}", "--prerelease=false", "--latest",
           "--notes", "Skywave's current release. Pis install it by themselves; skywave-bundle.zip is also the offline "
                      "installer (see the Software steps).")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--promote", type=int, metavar="BUILD", help="give an already published build to families")
    args = ap.parse_args(argv)
    if args.promote:
        promote(args.promote)
    else:
        print(f"published build {publish()} to the test channel")
    return 0


if __name__ == "__main__":
    sys.exit(main())
