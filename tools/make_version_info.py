"""Write build/version_info.txt (the Windows file-properties resource) from pulmonix.paths.APP_VERSION."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pulmonix.paths import APP_NAME, APP_VERSION  # noqa: E402

TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}), prodvers=({v}), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'B.Tech minor project'),
      StringStruct('FileDescription', '{name} - AI-assisted chest X-ray analysis (research prototype)'),
      StringStruct('FileVersion', '{dotted}'),
      StringStruct('InternalName', '{name}'),
      StringStruct('LegalCopyright', 'Research prototype - not a medical device'),
      StringStruct('OriginalFilename', '{name}.exe'),
      StringStruct('ProductName', '{name}'),
      StringStruct('ProductVersion', '{dotted}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def main():
    parts = [int(x) for x in APP_VERSION.split(".")[:3]] + [0] * 3
    parts = parts[:4] if len(parts) >= 4 else parts + [0]
    nums = parts[:4]
    out = ROOT / "build" / "version_info.txt"
    out.parent.mkdir(exist_ok=True)
    out.write_text(TEMPLATE.format(v=", ".join(map(str, nums)), dotted=".".join(map(str, nums)), name=APP_NAME), encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    main()
