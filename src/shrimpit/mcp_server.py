"""Local MCP server (stdio) exposing the Shrimp'It engine to AI clients; it never imports Qt.

The client launches it on demand (``shrimpit-mcp``), talks to it over stdin/stdout and the process ends
with the session: no window and no network port. Only ``stdout`` carries the protocol; diagnostics go to
``stderr``. Folders are restricted to the ones given with ``--input-dir``, ``--output-dir`` and
``--allow-dir`` or the ``SHRIMPIT_MCP_*`` variables (see ``docs/mcp.md``).
"""

import argparse
import logging
import os
import sys
import uuid
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Annotated, Literal

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field

from shrimpit import __version__, refined_palette
from shrimpit.engine import EXTENSIONS, SUFFIXES
from shrimpit.errors import ConversionError, describe_error
from shrimpit.filenames import validate_filename
from shrimpit.limits import MAX_INPUT_PIXELS, MAX_OUTPUT_PIXELS
from shrimpit.mcp_access import MAX_FILES_PER_CALL, Access, Source, claim_name
from shrimpit.processing import Options, image_info, process, suggested_name
from shrimpit.upscale import UpscaleSettings

LOG = logging.getLogger("shrimpit.mcp")
ENV_INPUT, ENV_OUTPUT, ENV_BOTH = (
    "SHRIMPIT_MCP_INPUT_DIRS",
    "SHRIMPIT_MCP_OUTPUT_DIRS",
    "SHRIMPIT_MCP_ALLOWED_DIRS",
)

Format = Literal["JPEG", "PNG", "WEBP"]
Inputs = Annotated[
    list[str],
    Field(
        min_length=1,
        max_length=MAX_FILES_PER_CALL,
        description=(
            "Absolute Windows paths of images (JPEG, PNG, WebP) and/or folders. A folder stands for the "
            "images it contains; its sub-folders are only searched when `recursive` is true."
        ),
    ),
]
Recursive = Annotated[
    bool, Field(description="Search sub-folders of the given folders. Off by default: top level only.")
]
OutputDir = Annotated[
    str | None,
    Field(description="Absolute folder for the results. Default: the first allowed output folder."),
]
Quality = Annotated[
    int, Field(ge=1, le=95, description="JPEG/WebP quality, 1 to 95. Ignored for PNG, which is lossless.")
]
KeepFormat = Annotated[
    Format | None,
    Field(
        description="Output format. Default: the format of each source image (Pixel Art always gives PNG)."
    ),
]


class FileResult(BaseModel):
    source: str = Field(description="The path as requested, or the file found inside a requested folder.")
    ok: bool
    output: str | None = Field(None, description="Path of the new file; the original is never modified.")
    format: Format | None = None
    input_size: tuple[int, int] | None = Field(None, description="Width and height before.")
    output_size: tuple[int, int] | None = Field(None, description="Width and height after.")
    input_bytes: int | None = None
    output_bytes: int | None = None
    saved_percent: float | None = Field(None, description="Negative when the file got heavier.")
    png_encoding: str | None = Field(
        None,
        description="PNG compression only: lossless, original, palette, palette_refined or palette_alpha.",
    )
    error: str | None = Field(None, description="Why this file was not processed (French).")


class BatchResult(BaseModel):
    operation: str
    output_dir: str
    total: int
    succeeded: int
    failed: int
    results: list[FileResult]


class ServerInfo(BaseModel):
    name: str
    version: str
    input_folders: list[str]
    output_folders: list[str]
    formats: list[str]
    max_input_megapixels: int
    max_output_megapixels: int
    max_files_per_call: int
    png_palette_engine: bool = Field(description="True when the native ExoQuant engine is loaded.")
    tools: list[str]


def build_server(access: Access) -> MCPServer:
    server = MCPServer(
        "shrimpit",
        title="Shrimp'It",
        version=__version__,
        instructions=(
            "Local image tools (JPEG, PNG, WebP): compress, convert, resize up and enlarge. Originals are "
            "never modified; each result is a new file. Call shrimpit_info first to see the allowed folders."
        ),
        log_level="WARNING",
    )
    writes = ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False
    )

    @server.tool(
        title="Shrimp'It information",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    async def shrimpit_info() -> ServerInfo:
        """Version, allowed input/output folders, supported formats and limits. Reads nothing from disk."""
        return ServerInfo(
            name="Shrimp'It MCP",
            version=__version__,
            input_folders=[str(path) for path in access.inputs],
            output_folders=[str(path) for path in access.outputs],
            formats=sorted(EXTENSIONS),
            max_input_megapixels=MAX_INPUT_PIXELS // 1_000_000,
            max_output_megapixels=MAX_OUTPUT_PIXELS // 1_000_000,
            max_files_per_call=MAX_FILES_PER_CALL,
            png_palette_engine=refined_palette.available(),
            tools=[tool.name for tool in await server.list_tools()],
        )

    @server.tool(title="Compress images", annotations=writes)
    async def shrimpit_compress_images(
        inputs: Inputs,
        ctx: Context,
        output_format: KeepFormat = None,
        quality: Quality = 80,
        recursive: Recursive = False,
        output_dir: OutputDir = None,
    ) -> BatchResult:
        """Make images lighter without resizing them: metadata (EXIF, GPS, ICC) is removed and PNG gets an
        automatic palette when it is lighter and visually faithful. Saves `<name>-min.<ext>`. Static JPEG,
        PNG and WebP up to 25 megapixels."""
        options = Options(output_format=output_format or "JPEG", quality=quality)
        return await _run(
            access, "compress", inputs, recursive, output_dir, options, output_format is None, ctx
        )

    @server.tool(title="Convert images", annotations=writes)
    async def shrimpit_convert_images(
        inputs: Inputs,
        output_format: Format,
        ctx: Context,
        quality: Quality = 80,
        recursive: Recursive = False,
        output_dir: OutputDir = None,
    ) -> BatchResult:
        """Convert images to JPEG, PNG or WebP at the same size. Transparency is flattened onto white for
        JPEG. Saves `<name>-min.<ext>`."""
        options = Options(output_format=output_format, quality=quality)
        return await _run(access, "convert", inputs, recursive, output_dir, options, False, ctx)

    @server.tool(title="Enlarge images by a factor", annotations=writes)
    async def shrimpit_upscale_images(
        inputs: Inputs,
        ctx: Context,
        scale: Annotated[Literal[2, 3, 4], Field(description="Enlargement factor: 2, 3 or 4.")] = 2,
        mode: Annotated[
            Literal["photo", "illustration", "pixel_art"],
            Field(
                description="photo (Lanczos + sharpening), illustration, or pixel_art (nearest neighbour, PNG only)."
            ),
        ] = "photo",
        output_format: KeepFormat = None,
        quality: Quality = 95,
        sharpen: Annotated[bool, Field(description="Photo mode: apply an unsharp mask.")] = True,
        sharpen_radius: Annotated[
            float, Field(ge=0.5, le=2, description="Photo mode: radius in pixels.")
        ] = 0.8,
        sharpen_amount: Annotated[int, Field(ge=0, le=100, description="Photo mode: strength in %.")] = 40,
        sharpen_threshold: Annotated[int, Field(ge=0, le=10, description="Photo mode: threshold.")] = 3,
        illustration_filter: Annotated[
            Literal["bicubic", "lanczos"], Field(description="Illustration mode: interpolation.")
        ] = "bicubic",
        recursive: Recursive = False,
        output_dir: OutputDir = None,
    ) -> BatchResult:
        """Enlarge images ×2, ×3 or ×4 with the Shrimp'It modes. Saves `<name>-x<factor>.<ext>`. The result
        is limited to 400 megapixels and to the memory available."""
        settings = UpscaleSettings(
            mode, illustration_filter, sharpen, sharpen_radius, sharpen_amount, sharpen_threshold
        )
        options = Options(
            enlarge=True,
            output_format=output_format or "JPEG",
            quality=quality,
            scale=scale,
            upscale=settings,
        )
        return await _run(
            access, "upscale", inputs, recursive, output_dir, options, output_format is None, ctx
        )

    @server.tool(title="Resize images up to given dimensions", annotations=writes)
    async def shrimpit_resize_images(
        inputs: Inputs,
        width: Annotated[int, Field(ge=1, description="Target width in pixels, larger than the source.")],
        ctx: Context,
        height: Annotated[
            int | None,
            Field(
                ge=1,
                description="Target height. Only with keep_ratio=false; otherwise computed from the width.",
            ),
        ] = None,
        keep_ratio: Annotated[
            bool, Field(description="Keep each image's proportions (height computed from `width`).")
        ] = True,
        mode: Annotated[
            Literal["photo", "illustration"],
            Field(description="Interpolation mode (pixel_art needs a factor)."),
        ] = "photo",
        output_format: KeepFormat = None,
        quality: Quality = 95,
        recursive: Recursive = False,
        output_dir: OutputDir = None,
    ) -> BatchResult:
        """Enlarge images to custom dimensions, as the Dimensions field of the app does. Like the app, it
        never shrinks: the target must be at least the source size in both directions. Saves
        `<name>-<width>x<height>.<ext>`."""
        if keep_ratio and height is not None:
            raise ToolError("Avec keep_ratio=true, donnez seulement la largeur ; la hauteur en découle.")
        if not keep_ratio and height is None:
            raise ToolError("Avec keep_ratio=false, donnez la largeur et la hauteur.")
        options = Options(
            enlarge=True,
            output_format=output_format or "JPEG",
            quality=quality,
            size=(width, height or width),
            keep_ratio=keep_ratio,
            upscale=UpscaleSettings(mode=mode),
        )
        return await _run(
            access, "resize", inputs, recursive, output_dir, options, output_format is None, ctx
        )

    return server


async def _run(
    access: Access,
    operation: str,
    inputs: list[str],
    recursive: bool,
    output_dir: str | None,
    options: Options,
    keep_format: bool,
    ctx: Context,
) -> BatchResult:
    """Validate once, then process each image on its own: one failure leaves the other results usable."""
    try:
        if options.enlarge:
            options.upscale.validate()
        folder = access.output_folder(output_dir)
        sources = access.sources(inputs, recursive)
    except ConversionError as error:
        raise ToolError(str(error)) from error
    results = []
    for index, source in enumerate(sources):
        work = partial(_process_one, source, folder, options, keep_format)
        results.append(await anyio.to_thread.run_sync(work))
        await ctx.report_progress(index + 1, len(sources))
    failed = sum(not result.ok for result in results)
    return BatchResult(
        operation=operation,
        output_dir=str(folder),
        total=len(results),
        succeeded=len(results) - failed,
        failed=failed,
        results=results,
    )


def _process_one(source: Source, folder: Path, options: Options, keep_format: bool) -> FileResult:
    if source.path is None:
        return FileResult(source=source.given, ok=False, error=source.error)
    temporary = None
    try:
        if keep_format:
            fmt = image_info(source.path).format
            if options.enlarge and options.upscale.mode == "pixel_art":
                fmt = "PNG"
            options = replace(options, output_format=fmt)
        name = suggested_name(source.path, options)
        validate_filename(name)
        # Written under a private name, then renamed to the first free final name: two clients can never
        # clobber each other, and the engine's own exclusive creation protects the temporary file.
        temporary = folder / f".shrimpit-{uuid.uuid4().hex}{SUFFIXES[options.output_format]}"
        result = process(source.path, temporary, options)
        final = claim_name(temporary, folder, name)
        temporary = None
        saved = (1 - result.output_bytes / result.input_bytes) * 100 if result.input_bytes else None
        return FileResult(
            source=source.given,
            ok=True,
            output=str(final),
            format=options.output_format,
            input_size=result.input_size,
            output_size=result.output_size,
            input_bytes=result.input_bytes,
            output_bytes=result.output_bytes,
            saved_percent=None if saved is None else round(saved, 1),
            png_encoding=result.png_encoding,
        )
    except ConversionError as error:
        return FileResult(source=source.given, ok=False, error=str(error))
    except OSError as error:
        return FileResult(source=source.given, ok=False, error=describe_error(error))
    except Exception:
        LOG.exception("Unexpected error while processing %s", source.given)
        return FileResult(
            source=source.given, ok=False, error="Erreur inattendue ; voir le journal du serveur."
        )
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _folders_from_environment(name: str) -> list[str]:
    return [part for part in os.environ.get(name, "").split(os.pathsep) if part.strip()]


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="shrimpit-mcp",
        description="Shrimp'It MCP server (stdio). Without a folder option, no folder is allowed.",
        epilog=f"Folders can also be set with {ENV_INPUT}, {ENV_OUTPUT} and {ENV_BOTH} (separated by ';').",
    )
    parser.add_argument(
        "--input-dir",
        action="extend",
        nargs="+",
        default=[],
        metavar="DIR",
        help="folder images are read from",
    )
    parser.add_argument(
        "--output-dir",
        action="extend",
        nargs="+",
        default=[],
        metavar="DIR",
        help="folder results are written to",
    )
    parser.add_argument(
        "--allow-dir",
        action="extend",
        nargs="+",
        default=[],
        metavar="DIR",
        help="folder for both reading and writing",
    )
    parser.add_argument("--version", action="version", version=f"shrimpit-mcp {__version__}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(
        stream=sys.stderr, level=logging.INFO, format="shrimpit-mcp %(levelname)s %(message)s"
    )
    both = [*args.allow_dir, *_folders_from_environment(ENV_BOTH)]
    try:
        access = Access.from_folders(
            [*args.input_dir, *_folders_from_environment(ENV_INPUT), *both],
            [*args.output_dir, *_folders_from_environment(ENV_OUTPUT), *both],
        )
    except ConversionError as error:
        print(f"shrimpit-mcp : {error}", file=sys.stderr)
        return 2
    if not access.inputs and not access.outputs:
        LOG.warning("No allowed folder configured: every tool call will be refused (see docs/mcp.md).")
    LOG.info("Shrimp'It MCP %s ready; read: %s; write: %s", __version__, access.inputs, access.outputs)
    build_server(access).run("stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
