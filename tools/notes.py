"""Release notes of one version, taken from CHANGELOG.md: python tools/notes.py 0.0.2"""
import os
import sys

ver = sys.argv[1]
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out, on = [], False
with open(os.path.join(root, "CHANGELOG.md"), encoding="utf-8") as f:
    for line in f:
        if line.startswith("## "):
            on = line[3:].strip().startswith(ver)
            continue
        if on:
            out.append(line.rstrip("\n"))
text = "\n".join(out).strip() or "PES 13 OTPE " + ver
text += ("\n\n**Download** `PES13.OTPE.%s.exe` below and double-click it (no install needed). "
         "Windows may warn that the program is not signed: More info > Run anyway." % ver)
sys.stdout.reconfigure(encoding="utf-8")
print(text)
