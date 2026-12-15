"""Release files of the Shrimp'It MCP server, next to the ReefKit convention files.

    python packaging/mcp_release.py package  --bundle dist/shrimpit-mcp --release release --stage build/mcpb
    python packaging/mcp_release.py finalize --release release
    python packaging/mcp_release.py verify   --release release [--require-installer]

Artifacts (stable names, X.Y.Z = version of ``src/shrimpit/__init__.py``):

    ShrimpIt-MCP-vX.Y.Z-win64.zip   shrimpit-mcp.exe at the root, for any client that starts a stdio command
    ShrimpIt-MCP-vX.Y.Z.mcpb        Claude Desktop extension built from the same server

``reefkit_release.py`` stays untouched (it is identical in every ReefKit repository): its SHA256SUMS.txt
is completed here with the two MCP files, and ``verify`` checks the whole file. Standard library plus
Pillow (icon of the extension), Python 3.11+.
"""

import argparse
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXE = "shrimpit-mcp.exe"
SUMS = "SHA256SUMS.txt"
NOTES = "release-notes.md"
MARKER = "## Shrimp'It MCP"
REPOSITORY = "https://github.com/AoHaneX/Shrimp-it"


class ReleaseError(Exception):
    pass


def version() -> str:
    text = (ROOT / "src" / "shrimpit" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__ = "(\d+\.\d+\.\d+)"', text, re.MULTILINE)
    if not match:
        raise ReleaseError("__version__ must be in the X.Y.Z form.")
    return match[1]


def names(release_version: str) -> tuple[str, str]:
    return f"ShrimpIt-MCP-v{release_version}-win64.zip", f"ShrimpIt-MCP-v{release_version}.mcpb"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def readme(release_version: str) -> str:
    return (
        f"Shrimp'It MCP {release_version}\r\n"
        "Serveur MCP local : il permet à une IA (Codex, Claude, Antigravity...) de compresser, convertir,\r\n"
        "redimensionner et agrandir les images de ce PC. Aucune fenêtre, aucun port réseau.\r\n\r\n"
        "1. Gardez ce dossier tel quel (shrimpit-mcp.exe et _internal côte à côte).\r\n"
        "2. Déclarez shrimpit-mcp.exe dans votre client avec les dossiers autorisés, par exemple :\r\n"
        '   shrimpit-mcp.exe --allow-dir "C:\\Users\\Nom\\Documents\\Shrimp\'It"\r\n'
        "3. Guide complet par client, vérification et désinstallation :\r\n"
        f"   {REPOSITORY}/blob/v{release_version}/docs/mcp.md\r\n"
    )


def package(bundle: Path, release: Path, stage: Path) -> None:
    """Write the ZIP and assemble the folder that ``mcpb pack`` turns into the extension."""
    from PIL import Image

    release_version = version()
    if not (bundle / EXE).is_file():
        raise ReleaseError(f"{EXE} is missing from {bundle}.")
    zip_name, _ = names(release_version)
    release.mkdir(parents=True, exist_ok=True)
    archive = release / zip_name
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for path in sorted(bundle.rglob("*")):
            if path.is_file():
                target.write(path, path.relative_to(bundle).as_posix())
        target.write(ROOT / "LICENSE", "LICENSE")
        target.writestr("LISEZMOI.txt", readme(release_version).encode("utf-8"))
    shutil.rmtree(stage, ignore_errors=True)
    shutil.copytree(bundle, stage / "server")
    shutil.copy(ROOT / "LICENSE", stage / "LICENSE")
    manifest = (
        (HERE / "mcpb" / "manifest.json").read_text(encoding="utf-8").replace("@VERSION@", release_version)
    )
    (stage / "manifest.json").write_text(manifest, encoding="utf-8", newline="\n")
    # Built from the mascot rather than stored as a second binary copy; the manifest wants 512 x 512.
    with Image.open(ROOT / "src" / "shrimpit" / "assets" / "branding" / "shrimpy.png") as mascot:
        mascot.convert("RGBA").resize((512, 512), Image.Resampling.LANCZOS).save(stage / "icon.png")
    print(archive)


def check_zip(path: Path) -> None:
    with zipfile.ZipFile(path) as bundle:
        entries = [entry.orig_filename for entry in bundle.infolist()]
        if bundle.testzip():
            raise ReleaseError(f"{path.name} is corrupt.")
    if EXE not in entries or "_internal/shrimpit/native/exoquant.dll" not in entries:
        raise ReleaseError(f"{path.name}: {EXE} or the palette engine is missing.")
    if any("\\" in name or ".." in PurePosixPath(name).parts or name.startswith("/") for name in entries):
        raise ReleaseError(f"{path.name} contains a non-portable path.")
    if any("pyside6" in name.lower() for name in entries):
        raise ReleaseError(f"{path.name} embeds Qt: the MCP server must not depend on it.")


def check_mcpb(path: Path, release_version: str) -> None:
    """The manifest must name the embedded program and its configuration exactly as the build wrote them."""
    with zipfile.ZipFile(path) as bundle:
        entries = set(bundle.namelist())
        manifest = json.loads(bundle.read("manifest.json"))
        if bundle.testzip():
            raise ReleaseError(f"{path.name} is corrupt.")
    server = manifest["server"]
    program = server["entry_point"]
    problems = []
    if manifest["manifest_version"] != "0.3" or manifest["version"] != release_version:
        problems.append("manifest_version or version")
    if server["type"] != "binary" or program not in entries or not program.endswith(EXE):
        problems.append("entry_point")
    if server["mcp_config"]["command"] != "${__dirname}/" + program:
        problems.append("mcp_config.command")
    if server["mcp_config"]["args"] != ["--allow-dir", "${user_config.allowed_directories}"]:
        problems.append("mcp_config.args")
    user_config = manifest["user_config"]["allowed_directories"]
    if (
        user_config["type"] != "directory"
        or not user_config.get("multiple")
        or not user_config.get("required")
    ):
        problems.append("user_config.allowed_directories")
    if manifest["compatibility"]["platforms"] != ["win32"] or manifest["icon"] not in entries:
        problems.append("platforms or icon")
    if "server/_internal/shrimpit/native/exoquant.dll" not in entries:
        problems.append("palette engine")
    if problems:
        raise ReleaseError(f"{path.name}: inconsistent manifest ({', '.join(problems)}).")


def french_size(path: Path) -> str:
    return f"{path.stat().st_size / (1024 * 1024):.1f} Mo".replace(".", ",")


def finalize(release: Path) -> list[str]:
    """Check both artifacts, add them to SHA256SUMS.txt and describe them in the release notes."""
    release_version = version()
    zip_name, mcpb_name = names(release_version)
    archive, extension = release / zip_name, release / mcpb_name
    for path in (archive, extension):
        if not path.is_file():
            raise ReleaseError(f"{path.name} is missing from {release}.")
    check_zip(archive)
    check_mcpb(extension, release_version)
    sums = release / SUMS
    if not sums.is_file():
        raise ReleaseError(f"{SUMS} is missing: run reefkit_release.py finalize first.")
    kept = [line for line in sums.read_text(encoding="ascii").splitlines() if "-MCP-v" not in line]
    added = [f"{sha256(path)}  {path.name}" for path in (archive, extension)]
    sums.write_text("\n".join([*kept, *added]) + "\n", encoding="ascii", newline="\n")
    notes_path = release / NOTES
    if notes_path.is_file():
        notes = notes_path.read_text(encoding="utf-8")
        section = notes_section(release_version, archive, extension)
        notes = re.sub(rf"{re.escape(MARKER)}.*?(?=^## )", "", notes, flags=re.S | re.M)
        anchor = "## Installation"
        if anchor not in notes:
            raise ReleaseError(f"{NOTES} has no '{anchor}' section to place the MCP files before.")
        notes_path.write_text(
            notes.replace(anchor, section + "\n" + anchor, 1), encoding="utf-8", newline="\n"
        )
    return added


def notes_section(release_version: str, archive: Path, extension: Path) -> str:
    guide = f"{REPOSITORY}/blob/v{release_version}/docs/mcp.md"
    return "\n".join(
        [
            f"{MARKER} (utiliser Shrimp'It avec une IA)",
            "",
            "Serveur MCP local pour Codex, Claude et Google Antigravity : compression, conversion, "
            "redimensionnement et agrandissement des images de votre PC, sans envoyer d'image sur Internet. "
            f"Installation, configuration par client et vérification : [guide MCP]({guide}).",
            "",
            "| Fichier | Usage | Taille | SHA-256 |",
            "| --- | --- | --- | --- |",
            f"| `{archive.name}` | Serveur autonome : extraire, puis déclarer `shrimpit-mcp.exe` dans le client | "
            f"{french_size(archive)} | `{sha256(archive)}` |",
            f"| `{extension.name}` | Extension Claude Desktop (double-clic ou Paramètres › Extensions) | "
            f"{french_size(extension)} | `{sha256(extension)}` |",
            "",
            "Leurs empreintes figurent aussi dans `SHA256SUMS.txt`.",
            "",
        ]
    )


def verify(release: Path, require_installer: bool = False) -> list[str]:
    """Every line of SHA256SUMS.txt must match its file; the portable ZIP and both MCP files must be listed.

    The installer is expected too with ``require_installer`` (the release workflow), optional otherwise.
    """
    sums = release / SUMS
    if not sums.is_file():
        raise ReleaseError(f"{SUMS} is missing from {release}.")
    entries: dict[str, str] = {}
    for number, line in enumerate(sums.read_text(encoding="ascii").splitlines(), 1):
        match = re.fullmatch(r"([0-9a-f]{64}) [ *](\S+)", line)
        if not match:
            raise ReleaseError(f"{SUMS}, line {number} is malformed: {line!r}.")
        entries[match[2]] = match[1]
    release_version = version()
    required = {f"ShrimpIt-v{release_version}-win64.zip", *names(release_version)}
    installer = f"ShrimpIt-v{release_version}-setup.exe"
    if require_installer:
        required.add(installer)
    if not required <= set(entries) <= required | {installer}:
        raise ReleaseError(f"{SUMS} must list {sorted(required)} and nothing else, found {sorted(entries)}.")
    report = []
    for name, digest in sorted(entries.items()):
        if sha256(release / name) != digest:
            raise ReleaseError(f"Wrong SHA-256 for {name}.")
        report.append(f"OK  {name}")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("version")
    build = commands.add_parser("package")
    build.add_argument("--bundle", type=Path, required=True)
    build.add_argument("--release", type=Path, required=True)
    build.add_argument("--stage", type=Path, required=True)
    commands.add_parser("finalize").add_argument("--release", type=Path, required=True)
    check = commands.add_parser("verify")
    check.add_argument("--release", type=Path, required=True)
    check.add_argument("--require-installer", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "version":
            print(version())
        elif args.command == "package":
            package(args.bundle, args.release, args.stage)
        elif args.command == "finalize":
            print("\n".join(finalize(args.release)))
        else:
            print("\n".join(verify(args.release, args.require_installer)))
    except (ReleaseError, OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
        print(f"ERREUR : {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
