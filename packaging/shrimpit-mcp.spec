# PyInstaller recipe of the MCP server: one folder with a console executable (stdio needs the standard
# streams; the client starts it hidden). Run it through scripts/build_mcp.ps1, which also checks the result.
# No Qt: the server only needs Pillow, the MCP SDK and the native palette engine.

import re
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = Path(SPECPATH).parent
SOURCE = ROOT / "src" / "shrimpit"
VERSION = re.search(r'__version__ = "([^"]+)"', (SOURCE / "__init__.py").read_text(encoding="utf-8"))[1]
NUMBERS = tuple(int(part) for part in VERSION.split(".")) + (0,)

VERSION_INFO = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    "040C04B0",
                    [
                        StringStruct("CompanyName", "BlueShrimp"),
                        StringStruct("FileDescription", "Shrimp'It MCP"),
                        StringStruct("FileVersion", VERSION),
                        StringStruct("InternalName", "shrimpit-mcp"),
                        StringStruct("LegalCopyright", "Code MIT"),
                        StringStruct("OriginalFilename", "shrimpit-mcp.exe"),
                        StringStruct("ProductName", "Shrimp'It MCP"),
                        StringStruct("ProductVersion", VERSION),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct("Translation", [0x040C, 1200])]),
    ],
)

PNG_ENGINE = SOURCE / "native" / "exoquant.dll"
if not PNG_ENGINE.is_file():
    raise SystemExit(f"Missing {PNG_ENGINE}: run scripts/build_png_engine.py first.")

analysis = Analysis(
    [str(ROOT / "packaging" / "mcp_launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=[(str(PNG_ENGINE), "shrimpit/native")],
    # Third-party licenses only: the application's artwork, sounds and font are not part of this package.
    datas=[(str(path), "shrimpit/assets/licenses") for path in (SOURCE / "assets" / "licenses").glob("*.txt") if "OFL" not in path.name],
    excludes=["tkinter", "PySide6", "shiboken6", "mcp.cli"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="shrimpit-mcp",
    console=True,
    version=VERSION_INFO,
    upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name="shrimpit-mcp", upx=False)
