# Builds dist/CodexFinder/CodexFinder.exe:  python -m PyInstaller --noconfirm CodexFinder.spec
import shutil
import sys

from PyInstaller.utils.win32 import versioninfo as v

sys.path[:0] = [SPECPATH, SPECPATH + "/tools"]
import config
import licences

# What Windows shows under Properties > Details
number = tuple(int(n) for n in config.VERSION.split(".")) + (0,)
details = {"CompanyName": config.DEVELOPER, "ProductName": "Codex Finder", "FileDescription": "Codex Finder",
           "ProductVersion": config.VERSION, "FileVersion": config.VERSION, "OriginalFilename": "CodexFinder.exe",
           "LegalCopyright": f"Copyright (c) {config.COPYRIGHT}. MIT licence."}
version = v.VSVersionInfo(
    ffi=v.FixedFileInfo(filevers=number, prodvers=number),
    kids=[v.StringFileInfo([v.StringTable("080904B0", [v.StringStruct(k, t) for k, t in details.items()])]),
          v.VarFileInfo([v.VarStruct("Translation", [0x0809, 1200])])])

a = Analysis(
    ["desktop.py"],
    datas=[(folder, folder) for folder in ("templates", "static", "data", "assets", "locales")] + [
        ("LICENSE", "."), (str(licences.gather(SPECPATH + "/build/licences")), "licences")],
    excludes=["tkinter"],  # only used when running app.py in a browser
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="CodexFinder", console=False,
          icon="assets/logo.ico", version=version)
coll = COLLECT(exe, a.binaries, a.datas, name="CodexFinder")
# Must sit beside the .exe. Without it, the portable version won't start when extracted with Windows' own Extract All
shutil.copy(SPECPATH + "/installer/CodexFinder.exe.config", coll.name)
