"""MCP server: folder policy, command line and a full stdio session (see scripts/verify_mcp.py)."""

import importlib.util
import os
import subprocess
import sys
import threading
from pathlib import Path

import anyio
import pytest
from PIL import Image

from shrimpit import mcp_server
from shrimpit.errors import ConversionError
from shrimpit.mcp_access import MAX_FILES_PER_CALL, Access, claim_name, real_path

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def folders(tmp_path):
    inputs, outputs = tmp_path / "entrées é", tmp_path / "sorties"
    inputs.mkdir()
    outputs.mkdir()
    return inputs, outputs


def test_the_server_never_imports_qt():
    code = "import sys, shrimpit.mcp_server; sys.exit(any(name.split('.')[0] in ('PySide6', 'shiboken6') for name in sys.modules))"
    assert (
        subprocess.run(
            [sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "PYTHONPATH": "src"}
        ).returncode
        == 0
    )


def test_stdio_session_on_the_sources(tmp_path):
    """Protocol, tools, engine parity, collisions, junctions and concurrent clients, as for the package."""
    spec = importlib.util.spec_from_file_location("verify_mcp", ROOT / "scripts" / "verify_mcp.py")
    verify = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verify)
    anyio.run(verify.run_checks, [sys.executable, "-m", "shrimpit.mcp_server"], tmp_path)
    assert verify.FAILURES == []


def test_relative_and_invalid_paths_are_refused():
    for value in ("photo.jpg", "", "   ", "C:photo.jpg", None, 3, "a\0b"):
        with pytest.raises(ConversionError):
            real_path(value)


def test_paths_must_be_inside_the_allowed_folders(folders):
    inputs, outputs = folders
    access = Access.from_folders([str(inputs)], [str(outputs)])
    assert access.input_path(str(inputs / "a.png")) == inputs.resolve() / "a.png"
    assert access.input_path(str(inputs).upper() + "\\A.PNG").name.lower() == "a.png"
    for path in (outputs / "a.png", inputs / ".." / "sorties" / "a.png", inputs.parent / "x.png"):
        with pytest.raises(ConversionError, match="hors des dossiers"):
            access.input_path(str(path))
    with pytest.raises(ConversionError, match="hors des dossiers"):
        access.output_folder(str(inputs))
    assert access.output_folder(None) == outputs.resolve()
    assert access.output_folder(str(outputs / "année" / "1")).is_dir()


def test_a_junction_leaving_the_allowed_folder_is_refused(folders, tmp_path):
    inputs, _ = folders
    secret = tmp_path / "secret"
    secret.mkdir()
    Image.new("RGB", (4, 4)).save(secret / "x.png")
    link = inputs / "lien"
    if subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(secret)], capture_output=True).returncode:
        pytest.skip("junctions unavailable")
    try:
        access = Access.from_folders([str(inputs)], [])
        with pytest.raises(ConversionError, match="hors des dossiers"):
            access.input_path(str(link / "x.png"))
        assert [s.path for s in access.sources([str(inputs)], recursive=True) if s.path] == []
    finally:
        os.rmdir(link)


def test_folders_are_flat_unless_recursive_and_deduplicated(folders):
    inputs, _ = folders
    (inputs / "sous").mkdir()
    for name in ("b.PNG", "a.jpg", "sous/c.webp", "note.txt"):
        Image.new("RGB", (2, 2)).save(inputs / name, format="PNG")
    access = Access.from_folders([str(inputs)], [])

    def names(recursive):
        return [s.path.name for s in access.sources([str(inputs), str(inputs / "a.jpg")], recursive)]

    assert names(False) == ["a.jpg", "b.PNG"]
    assert names(True) == ["a.jpg", "b.PNG", "c.webp"]
    empty = access.sources([str(inputs / "sous" / "..")], False)
    assert len(empty) == 2 and all(s.error is None for s in empty)


def test_an_empty_or_missing_input_is_reported_not_raised(folders):
    inputs, _ = folders
    (inputs / "vide").mkdir()
    access = Access.from_folders([str(inputs)], [])
    errors = [s.error for s in access.sources([str(inputs / "vide"), str(inputs / "absent.png")])]
    assert errors == ["Aucune image JPEG, PNG ou WebP dans ce dossier.", "Fichier ou dossier introuvable."]


def test_one_call_is_bounded(folders):
    inputs, _ = folders
    access = Access.from_folders([str(inputs)], [])
    with pytest.raises(ConversionError, match="Trop de fichiers"):
        access.sources([str(inputs / f"{n}.png") for n in range(MAX_FILES_PER_CALL + 1)])


def test_configured_folders_must_exist_and_not_be_a_drive(tmp_path):
    with pytest.raises(ConversionError, match="introuvable"):
        Access.from_folders([str(tmp_path / "absent")], [])
    with pytest.raises(ConversionError, match="racine"):
        Access.from_folders([tmp_path.anchor], [])


def test_claim_name_never_overwrites_even_with_threads(tmp_path):
    claimed, lock = [], threading.Lock()

    def worker(index):
        temporary = tmp_path / f".tmp-{index}.png"
        temporary.write_bytes(bytes([index]))
        final = claim_name(temporary, tmp_path, "photo-min.png")
        with lock:
            claimed.append(final)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len({p.name.lower() for p in claimed}) == 12
    assert sorted(p.read_bytes()[0] for p in claimed) == list(range(12))
    assert (tmp_path / "photo-min.png").exists() and (tmp_path / "photo-min-12.png").exists()


def test_command_line_and_environment(monkeypatch, tmp_path, capsys):
    args = mcp_server.parse_arguments(["--allow-dir", "a", "b", "--input-dir", "c"])
    assert (args.allow_dir, args.input_dir, args.output_dir) == (["a", "b"], ["c"], [])
    monkeypatch.setenv(mcp_server.ENV_BOTH, f"x{os.pathsep}{os.pathsep} {os.pathsep}y")
    assert mcp_server._folders_from_environment(mcp_server.ENV_BOTH) == ["x", "y"]
    assert mcp_server.main(["--input-dir", str(tmp_path / "absent")]) == 2
    assert "introuvable" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        mcp_server.parse_arguments(["--version"])
    assert capsys.readouterr().out.strip() == f"shrimpit-mcp {mcp_server.__version__}"
