"""Gathers the licences of everything packed into the .exe, as their terms require."""
import importlib.metadata as metadata
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def gather(folder):
    folder = Path(folder)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    names = re.findall(r"^([\w-]+)==", (ROOT / "requirements.txt").read_text("utf-8"), re.M)
    for name in names:
        dist = metadata.distribution(name)
        texts = [f for f in dist.files or [] if re.search(r"licen[cs]e|copying|notice", f.name, re.I)
                 and f.suffix.lower() in ("", ".txt", ".md", ".rst")]
        out = [f"{name} {dist.version}\n{dist.metadata['Home-page'] or ''}\n"]
        out += [f"--- {f} ---\n{dist.locate_file(f).read_text('utf-8', 'replace')}" for f in texts]
        if not texts:
            out.append(f"Licence: {dist.metadata['License'] or 'see the project page'}. Author: {dist.metadata['Author']}")
        (folder / f"{name}.txt").write_text("\n".join(out), "utf-8")
    shutil.copy(Path(sys.base_prefix) / "LICENSE.txt", folder / "python.txt")
    shutil.copy(ROOT / "installer" / "webview2-licence.txt", folder / "webview2.txt")
    shutil.copy(ROOT / "data" / "region_map_LICENSE.txt", folder / "region-map.txt")
    shutil.copy(ROOT / "data" / "region_names_LICENSE.txt", folder / "region-names.txt")
    return folder
