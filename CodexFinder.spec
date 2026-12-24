# Builds dist/CodexFinder/CodexFinder.exe:  python -m PyInstaller --noconfirm CodexFinder.spec
a = Analysis(
    ["desktop.py"],
    datas=[(folder, folder) for folder in ("templates", "static", "data", "assets")] + [("LICENSE", ".")],
    excludes=["tkinter"],  # only used when running app.py in a browser
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="CodexFinder", console=False, icon="assets/logo.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="CodexFinder")
