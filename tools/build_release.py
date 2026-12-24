"""Builds everything for a release into dist/: the app, a portable .zip, an installer and checksums.

    python tools/build_release.py --iscc path/to/ISCC.exe [--tag v0.9.0-beta]

ISCC.exe is Inno Setup's compiler. Without it, the installer is skipped.
"""
import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
import config

parser = argparse.ArgumentParser()
parser.add_argument("--iscc")
parser.add_argument("--tag", help="stop unless this matches VERSION in config.py")
args = parser.parse_args()
if args.tag and args.tag.removeprefix("v").split("-")[0] != config.VERSION:
    sys.exit(f"The tag is {args.tag}, but VERSION in config.py is {config.VERSION}")

dist = ROOT / "dist"
for old in dist.glob("CodexFinder-*"):
    old.unlink()
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "ERROR", "CodexFinder.spec"],
               cwd=ROOT, check=True)
name = f"CodexFinder-{config.VERSION}"
made = [Path(shutil.make_archive(str(dist / f"{name}-portable"), "zip", dist, "CodexFinder"))]
if args.iscc:
    subprocess.run([args.iscc, "/Qp", f"/DAppVersion={config.VERSION}", f"/DDeveloper={config.DEVELOPER}",
                    f"/DProjectUrl={config.PROJECT_URL}", str(ROOT / "installer" / "CodexFinder.iss")], check=True)
    made.append(dist / f"{name}-setup.exe")
sums = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in made)
(dist / f"{name}-SHA256.txt").write_text(sums, "utf-8")
print(sums)
