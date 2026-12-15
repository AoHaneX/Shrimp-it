"""Folder policy of the MCP server: what it may read and where it may write, checked on resolved paths.

Every check runs on ``os.path.realpath`` results, so symbolic links and junctions are followed before the
comparison: a link inside an allowed folder that points outside it is refused. No Qt dependency.
"""

import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from shrimpit.engine import EXTENSIONS
from shrimpit.errors import ConversionError, describe_error

SUPPORTED_SUFFIXES = frozenset(suffix for suffixes in EXTENSIONS.values() for suffix in suffixes)
# One call stays short enough for the tool timeout of AI clients; larger sets are split over several calls.
MAX_FILES_PER_CALL = 100
TOO_MANY = (
    f"Trop de fichiers : {MAX_FILES_PER_CALL} au maximum par appel, répartissez-les sur plusieurs appels."
)


def real_path(value: object) -> Path:
    """Resolve an absolute path, following links; a relative path would depend on the client's folder."""
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ConversionError("Chemin invalide.")
    path = Path(value)
    if not path.is_absolute():
        raise ConversionError("Le chemin doit être absolu, par exemple C:\\Users\\Nom\\Images\\photo.jpg.")
    return Path(os.path.realpath(path))


def _inside(path: Path, roots: Iterable[Path]) -> bool:
    return any(path == root or path.is_relative_to(root) for root in roots)


@dataclass(frozen=True)
class Source:
    """One requested input: a readable file, or the reason it cannot be processed."""

    given: str
    path: Path | None = None
    error: str | None = None


@dataclass(frozen=True)
class Access:
    inputs: tuple[Path, ...] = ()
    outputs: tuple[Path, ...] = ()

    @classmethod
    def from_folders(cls, inputs: Iterable[str], outputs: Iterable[str]) -> "Access":
        """Build the policy from configured folders, which must exist and not be a whole drive."""
        return cls(tuple(_root(value) for value in inputs), tuple(_root(value) for value in outputs))

    def input_path(self, value: object) -> Path:
        path = real_path(value)
        if not _inside(path, self.inputs):
            raise ConversionError("Chemin hors des dossiers autorisés en lecture (voir shrimpit_info).")
        return path

    def output_folder(self, value: str | None) -> Path:
        """The folder receiving the results; it is created inside an allowed folder when missing."""
        if not self.outputs:
            raise ConversionError(
                "Aucun dossier de sortie autorisé : configurez le serveur (voir shrimpit_info)."
            )
        if value is None:
            return self.outputs[0]
        folder = real_path(value)
        if not _inside(folder, self.outputs):
            raise ConversionError(
                "Dossier de sortie hors des dossiers autorisés en écriture (voir shrimpit_info)."
            )
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ConversionError(describe_error(exc)) from exc
        # Resolve again: a link could have replaced a missing part of the path in the meantime.
        folder = real_path(str(folder))
        if not _inside(folder, self.outputs) or not folder.is_dir():
            raise ConversionError(
                "Dossier de sortie hors des dossiers autorisés en écriture (voir shrimpit_info)."
            )
        return folder

    def sources(self, values: Iterable[str], recursive: bool = False) -> list[Source]:
        """Expand files and folders into at most ``MAX_FILES_PER_CALL`` images, each checked on its real path."""
        found: dict[Path, Source] = {}
        failed: list[Source] = []
        for value in values:
            if len(found) + len(failed) >= MAX_FILES_PER_CALL:
                raise ConversionError(TOO_MANY)
            try:
                path = self.input_path(value)
                from_folder = path.is_dir()
                if from_folder:
                    files = self._folder_images(path, recursive)
                    if not files:
                        raise ConversionError("Aucune image JPEG, PNG ou WebP dans ce dossier.")
                elif path.exists():
                    files = [path]
                else:
                    raise ConversionError(describe_error(FileNotFoundError()))
            except ConversionError as error:
                failed.append(Source(str(value), error=str(error)))
                continue
            for file in files:
                found.setdefault(file, Source(str(file) if from_folder else str(value), file))
        if len(found) + len(failed) > MAX_FILES_PER_CALL:
            raise ConversionError(TOO_MANY)
        return [*found.values(), *failed]

    def _folder_images(self, folder: Path, recursive: bool) -> list[Path]:
        images = []
        for current, folders, names in os.walk(folder):
            # Never descend through a link or junction that leaves the allowed folders.
            folders[:] = sorted(
                name
                for name in folders
                if recursive and _inside(real_path(str(Path(current, name))), self.inputs)
            )
            for name in sorted(names):
                path = Path(current, name)
                if path.suffix.lower() in SUPPORTED_SUFFIXES:
                    real = real_path(str(path))
                    if _inside(real, self.inputs) and real.is_file():
                        images.append(real)
            if len(images) > MAX_FILES_PER_CALL:
                break
        return images


def _root(value: str) -> Path:
    path = real_path(value)
    if not path.is_dir():
        raise ConversionError(f"Dossier autorisé introuvable : {value}")
    if path.parent == path:
        raise ConversionError(f"Choisissez un sous-dossier plutôt que la racine d'un disque : {value}")
    return path


def claim_name(temporary: Path, folder: Path, name: str) -> Path:
    """Move ``temporary`` to the first free name ``name``, ``name-2``, ... without ever overwriting.

    Renaming onto an existing file fails on Windows, so two clients writing the same names at the same
    time each end up with their own file. shortcut: POSIX ``rename`` would overwrite, this server targets Windows.
    """
    stem, suffix = Path(name).stem, Path(name).suffix
    for index in range(1, 10_000):
        candidate = folder / (name if index == 1 else f"{stem}-{index}{suffix}")
        try:
            os.rename(temporary, candidate)
        except (FileExistsError, PermissionError):
            if candidate.exists():
                continue
            raise
        return candidate
    raise ConversionError("Impossible de trouver un nom de sortie libre.")
