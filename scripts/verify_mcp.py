"""Check a Shrimp'It MCP server through a real stdio session: protocol, tools, results and folder limits.

    python scripts/verify_mcp.py                         # the sources: python -m shrimpit.mcp_server
    python scripts/verify_mcp.py --exe path\\shrimpit-mcp.exe   # a packaged build (ZIP extracted anywhere)

Everything happens in a temporary folder whose name has spaces and accents; the user's files are never
touched. Parity checks compare the produced bytes with a direct call of the engine, so this script needs
the ``shrimpit`` package (the project's virtual environment). Exit code 0 only if every check passes.
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import anyio
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from PIL import Image

from shrimpit import __version__
from shrimpit.engine import convert_image, upscale_image
from shrimpit.upscale import UpscaleSettings

TOOLS = {
    "shrimpit_info",
    "shrimpit_compress_images",
    "shrimpit_convert_images",
    "shrimpit_upscale_images",
    "shrimpit_resize_images",
}
FAILURES: list[str] = []
FROZEN = False


def check(name: str, condition: bool, detail: object = "") -> None:
    print(("OK   " if condition else "FAIL ") + name + ("" if condition else f"  -> {detail}"))
    if not condition:
        FAILURES.append(name)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_images(folder: Path) -> dict[str, Path]:
    folder.mkdir(parents=True)
    photo = Image.linear_gradient("L").resize((400, 300)).convert("RGB")
    paths = {
        "photo": folder / "Mon été à Paris.jpg",
        "alpha": folder / "logo transparent.png",
        "webp": folder / "image.webp",
        "bad": folder / "corrompue.png",
        "text": folder / "notes.txt",
    }
    photo.save(paths["photo"], quality=95)
    Image.new("RGBA", (64, 48), (20, 120, 200, 140)).save(paths["alpha"])
    photo.save(paths["webp"])
    paths["bad"].write_bytes(b"pas une image")
    paths["text"].write_text("pas une image", encoding="utf-8")
    return paths


def parameters(
    command: list[str], *arguments: str, env: dict[str, str] | None = None
) -> StdioServerParameters:
    return StdioServerParameters(command=command[0], args=[*command[1:], *arguments], env=env)


async def call(session: ClientSession, tool: str, **arguments):
    result = await session.call_tool(tool, arguments)
    return result.is_error, result.structured_content or {}, result


async def run_checks(command: list[str], root: Path) -> None:
    inputs, outputs, outside = root / "images à traiter", root / "résultats", root / "interdit"
    sources = make_images(inputs)
    secret = make_images(outside)["photo"]
    (inputs / "sous dossier").mkdir()
    Image.new("RGB", (30, 20), "red").save(inputs / "sous dossier" / "profond.jpg")
    outputs.mkdir()
    link = inputs / "lien"
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
    before = {path: digest(path) for path in sources.values()}

    async with stdio_client(
        parameters(command, "--input-dir", str(inputs), "--output-dir", str(outputs))
    ) as streams:
        async with ClientSession(*streams) as session:
            init = await session.initialize()
            check(
                "initialize",
                init.server_info.name == "shrimpit" and init.server_info.version == __version__,
                init.server_info,
            )
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            check("tools discovered", set(tools) == TOOLS, sorted(tools))
            check(
                "schemas are strict",
                all(tool.input_schema.get("type") == "object" for tool in tools.values()),
            )
            recursive = tools["shrimpit_compress_images"].input_schema["properties"]["recursive"]
            check("recursive is off by default", recursive.get("default") is False, recursive)

            failed, info, _ = await call(session, "shrimpit_info")
            check(
                "info",
                not failed and info["version"] == __version__ and info["png_palette_engine"] is True,
                info,
            )
            check("info lists folders", info["input_folders"] == [str(inputs.resolve())], info)

            # Compression: same format, parity with the engine, original untouched, valid file.
            failed, batch, _ = await call(
                session, "shrimpit_compress_images", inputs=[str(sources["photo"])], quality=60
            )
            item = batch["results"][0] if batch else {}
            check("compress ok", not failed and item.get("ok"), batch)
            output = Path(item.get("output", "?"))
            expected = root / "attendu.jpg"
            convert_image(sources["photo"], expected, "JPEG", 60)
            check(
                "compress parity with the engine",
                output.is_file() and output.read_bytes() == expected.read_bytes(),
            )
            with Image.open(output) as image:
                check(
                    "compress output opens", image.format == "JPEG" and image.size == (400, 300), image.format
                )
            check(
                "compress result fields",
                item.get("input_size") == [400, 300] and item.get("output_bytes") == output.stat().st_size,
                item,
            )
            check("output named <name>-min", output.name == "Mon été à Paris-min.jpg", output.name)

            # Collision: the same request again never overwrites.
            failed, again, _ = await call(
                session, "shrimpit_compress_images", inputs=[str(sources["photo"])], quality=60
            )
            second = Path(again["results"][0]["output"])
            check(
                "collision gets a new name",
                second.name == "Mon été à Paris-min-2.jpg" and output.is_file(),
                second.name,
            )

            # Batch with a folder: a corrupt image and a text file fail alone; sub-folders and links are skipped.
            failed, batch, _ = await call(
                session, "shrimpit_convert_images", inputs=[str(inputs)], output_format="WEBP"
            )
            ok = {Path(r["source"]).name for r in batch["results"] if r["ok"]}
            bad = {Path(r["source"]).name: r["error"] for r in batch["results"] if not r["ok"]}
            check(
                "batch keeps valid results",
                ok == {"Mon été à Paris.jpg", "logo transparent.png", "image.webp"},
                batch,
            )
            check("batch reports the invalid image", "corrompue.png" in bad and bad["corrompue.png"], bad)
            check(
                "batch is not recursive by default",
                not any("profond" in r["source"] for r in batch["results"]),
                batch,
            )
            check(
                "junction to a forbidden folder is not followed",
                not any("interdit" in r["source"] for r in batch["results"]),
                batch,
            )
            webp = Path(
                next(r["output"] for r in batch["results"] if r["ok"] and r["source"].endswith(".jpg"))
            )
            with Image.open(webp) as image:
                check("convert output is WebP", image.format == "WEBP", image.format)
            failed, deep, _ = await call(
                session, "shrimpit_convert_images", inputs=[str(inputs)], output_format="PNG", recursive=True
            )
            check(
                "recursive finds sub-folders",
                any("profond" in r["source"] and r["ok"] for r in deep["results"]),
                deep,
            )
            check(
                "recursion still skips the junction",
                not any("interdit" in r["source"] for r in deep["results"]),
                deep,
            )

            # Upscaling: parity for the default photo mode and for Pixel Art.
            failed, up, _ = await call(
                session, "shrimpit_upscale_images", inputs=[str(sources["photo"])], scale=2
            )
            expected = root / "attendu-x2.jpg"
            upscale_image(sources["photo"], expected, 2, "JPEG", 95, settings=UpscaleSettings())
            produced = Path(up["results"][0]["output"]) if up else Path("?")
            check(
                "upscale parity with the engine",
                produced.is_file() and produced.read_bytes() == expected.read_bytes(),
                up,
            )
            check("upscale size", up["results"][0]["output_size"] == [800, 600], up)
            failed, pixel, _ = await call(
                session, "shrimpit_upscale_images", inputs=[str(sources["alpha"])], scale=3, mode="pixel_art"
            )
            expected = root / "attendu-pixel.png"
            upscale_image(
                sources["alpha"], expected, 3, "PNG", 95, settings=UpscaleSettings(mode="pixel_art")
            )
            produced = Path(pixel["results"][0]["output"])
            check(
                "pixel art parity",
                produced.read_bytes() == expected.read_bytes() and produced.suffix == ".png",
                pixel,
            )
            with Image.open(produced) as image:
                check(
                    "transparency kept", "A" in image.getbands() or "transparency" in image.info, image.mode
                )

            # Resizing keeps the proportions; the engine never shrinks.
            failed, size, _ = await call(
                session, "shrimpit_resize_images", inputs=[str(sources["photo"])], width=600
            )
            check("resize keeps the ratio", size["results"][0]["output_size"] == [600, 450], size)
            failed, shrink, _ = await call(
                session, "shrimpit_resize_images", inputs=[str(sources["photo"])], width=100
            )
            check(
                "resize never shrinks",
                not shrink["results"][0]["ok"] and shrink["results"][0]["error"],
                shrink,
            )
            failed, _, _ = await call(
                session, "shrimpit_resize_images", inputs=[str(sources["photo"])], width=600, height=100
            )
            check("keep_ratio with a height is refused", failed)

            # Limits: forbidden, relative and traversal paths, forbidden output folder.
            traversal = str(inputs / ".." / "interdit" / sources["photo"].name)
            failed, denied, _ = await call(
                session,
                "shrimpit_compress_images",
                inputs=[str(secret), "relatif.jpg", traversal, str(link / secret.name)],
            )
            check(
                "paths outside the allowed folders are refused",
                denied["failed"] == 4 and denied["succeeded"] == 0,
                denied,
            )
            check("a junction could be created for the test", made.returncode == 0, made.stderr)
            failed, _, refused = await call(
                session, "shrimpit_compress_images", inputs=[str(sources["photo"])], output_dir=str(outside)
            )
            check("output folder outside is refused", failed, refused)
            failed, _, refused = await call(
                session, "shrimpit_compress_images", inputs=[str(sources["photo"])], quality=0
            )
            check("invalid quality is refused", failed, refused)

    # Two clients, two processes, the same names at the same time: nothing is overwritten.
    names: list[str] = []

    async def client() -> None:
        async with stdio_client(parameters(command, "--allow-dir", str(root))) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                _, batch, _ = await call(
                    session,
                    "shrimpit_compress_images",
                    inputs=[str(inputs / "image.webp")] * 1 + [str(sources["alpha"])],
                    output_dir=str(root / "parallèle"),
                )
                names.extend(r["output"] for r in batch["results"] if r["ok"])

    async with anyio.create_task_group() as group:
        for _ in range(4):
            group.start_soon(client)
    check("concurrent clients never collide", len(names) == 8 and len(set(names)) == 8, names)

    # Configuration through the environment, as an extension would pass it.
    env = {"SHRIMPIT_MCP_ALLOWED_DIRS": f"{inputs};{outputs}"}
    async with stdio_client(parameters(command, env=env)) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()
            _, info, _ = await call(session, "shrimpit_info")
            check("folders from the environment", len(info["input_folders"]) == 2, info)

    leftovers = [p for p in root.rglob(".shrimpit-*")]
    check("no temporary file left behind", not leftovers, leftovers)
    check("originals untouched", {path: digest(path) for path in before} == before)
    check(
        "forbidden folder untouched",
        sorted(p.name for p in outside.iterdir())
        == sorted(
            ["Mon été à Paris.jpg", "logo transparent.png", "image.webp", "corrompue.png", "notes.txt"]
        ),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--exe", type=Path, help="packaged shrimpit-mcp.exe (default: python -m shrimpit.mcp_server)"
    )
    args = parser.parse_args()
    global FROZEN
    FROZEN = args.exe is not None
    command = [str(args.exe.resolve())] if args.exe else [sys.executable, "-m", "shrimpit.mcp_server"]
    print("Server:", " ".join(command))
    root = Path(tempfile.mkdtemp(prefix="Shrimp'It MCP é "))
    try:
        anyio.run(run_checks, command, root)
    finally:
        # rmtree would follow nothing into the junction (it only removes the link), but be explicit.
        link = root / "images à traiter" / "lien"
        if link.exists():
            os.rmdir(link)
        shutil.rmtree(root, ignore_errors=True)
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nAll checks passed.")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
