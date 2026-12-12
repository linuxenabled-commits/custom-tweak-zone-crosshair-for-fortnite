"""Build the transfer package: one text file plus one zip."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import zipfile

SRC = ["reticle_overlay.py", "reticle_app.py", "contribute.py", "tray.py", "ReticleApp.pyw",
       "run_tests.py", "tools/offset_test.py", "tools/check_detect.py",
       "tools/import_contributions.py", "tools/make_samples.py", "tools/make_icon.py",
       "docs/OWNER_SETUP.md", "README.md", "CHANGELOG.md"]
DOC = "HANDOVER.md"
OUT_MD = "handover_package.md"
OUT_ZIP = "reticle_handover.zip"


def fence(name, text):
    lang = "python" if name.endswith(".py") else "text"
    return (f"\n\n## File: `{name}` ({len(text.splitlines())} lines)\n\n"
            f"```{lang}\n{text}\n```\n")


doc = open(DOC, encoding="utf-8").read()
parts = [doc,
         "\n\n---\n\n# Source code\n\nEvery file below is complete. The tool "
         "runs with `reticle_overlay.py` and the two libraries listed in "
         "section 2 of the guide.\n"]
for name in SRC:
    parts.append(fence(name, open(name, encoding="utf-8").read()))
parts.append("\n\n# Images\n\nThe `samples/` folder in "
             "`reticle_handover.zip` has 14 PNG frames (284x284, shown 2x) "
             "from `--calibrate`, named `rifle_hip`, `rifle_aim`, "
             "`shotgun_hip`, `shotgun_aim`, `other_hip`, `other_aim`, "
             "`pickaxe`, plus the old screen screenshots. Use them as ground "
             "truth: they are real captures from the game.\n")

text = "".join(parts)
with open(OUT_MD, "w", encoding="utf-8", newline="\n") as f:
    f.write(text)

with zipfile.ZipFile(OUT_ZIP, "w", zipfile.ZIP_DEFLATED) as z:
    for name in SRC + [DOC, OUT_MD]:
        z.write(name, name)
    for root, _dirs, files in os.walk("samples"):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            z.write(p, p.replace(os.sep, "/"))

print(f"{OUT_MD}: {len(text)} chars, {len(text.splitlines())} lines")
print(f"{OUT_ZIP}: {os.path.getsize(OUT_ZIP)} bytes")
