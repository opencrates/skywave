"""Run inside the installer test's container (deploy/test/run.sh): make a release from a bundle folder, sign it with a
throwaway key, and let the real updater take it from a stand-in for GitHub, with the real installer.

    python fake_release.py <bundle folder> <build number>     (exit status: the updater's)
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from skywave_center import update

bundle, build = Path(sys.argv[1]), int(sys.argv[2])
work = Path(tempfile.mkdtemp())

# the same bundle, saying it is this build
copy = work / "skywave-bundle"
shutil.copytree(bundle, copy)
tarball = next((copy / "release").glob("*.tar.gz"))
with tarfile.open(tarball) as t:
    t.extractall(work / "app", filter="tar")
(work / "app" / "BUILD").write_text(f"{build}\n")
with tarfile.open(tarball, "w:gz") as t:
    t.add(work / "app", arcname=".")
names = sorted(str(p.relative_to(copy)) for p in copy.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
(copy / "SHA256SUMS").write_text("".join(f"{hashlib.sha256((copy / n).read_bytes()).hexdigest()}  {n}\n" for n in names))

archive = work / update.BUNDLE
with zipfile.ZipFile(archive, "w") as z:
    for n in [*names, "SHA256SUMS"]:
        z.write(copy / n, f"skywave-bundle/{n}")
manifest = work / update.MANIFEST
manifest.write_text(json.dumps({"build": build, "size": archive.stat().st_size,
                                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}))
key = work / "key"
subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", update.NAMESPACE, str(manifest)], check=True,
               capture_output=True)
signers = work / "signers"
signers.write_text(f'{update.SIGNER} namespaces="{update.NAMESPACE}" {" ".join(Path(f"{key}.pub").read_text().split()[:2])}\n')

files = {f"{update.DOWNLOADS}build-{build}/{p.name}": p for p in (archive, manifest, work / update.SIGNATURE)}


class Stand(update.Host):
    def fetch(self, url, limit):
        release = {"tag_name": f"build-{build}", "draft": False, "prerelease": False,
                   "assets": [{"name": p.name, "browser_download_url": u} for u, p in files.items()]}
        if url == update.LATEST:                  # the stable channel asks for the one promoted release
            return json.dumps(release).encode()
        if url == update.RELEASES:
            return json.dumps([release]).encode()
        return files[url].read_bytes()

    def download(self, url, dest, limit):
        shutil.copy(files[url], dest)

    def install(self, script, login):               # the same command, plus what a container needs
        return subprocess.run(["bash", str(script), "--no-reboot", "--not-a-pi", "--user", login]).returncode


code, said = update.update(Stand(signers=signers), force=True)
print(said, flush=True)
sys.exit(code)
