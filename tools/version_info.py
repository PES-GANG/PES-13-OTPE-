"""Writes a PyInstaller version resource (--version-file) for the current __version__.

Usage: python tools/version_info.py [version_info.txt]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pes13otpe import __version__  # noqa: E402

TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({filevers}),
    prodvers=({prodvers}),
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'javierchileno33'),
        StringStruct('FileDescription', 'PES 13 OTPE'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', 'PES13.OTPE'),
        StringStruct('OriginalFilename', 'PES13.OTPE.{version}.exe'),
        StringStruct('ProductName', 'PES 13 OTPE'),
        StringStruct('ProductVersion', '{version}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def build(version):
    parts = [int(p) for p in version.split(".") if p.isdigit()][:4]
    parts += [0] * (4 - len(parts))
    nums = ", ".join(str(p) for p in parts)
    return TEMPLATE.format(filevers=nums, prodvers=nums, version=version)


def main(argv):
    text = build(__version__)
    if argv:
        with open(argv[0], "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
