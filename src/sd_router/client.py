import os
import shlex
import shutil
import subprocess
import sys
from argparse import ArgumentParser
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

import httpx
from sd_models import cli


def command_parser(command: str) -> ArgumentParser:
    match command:
        case "moss_int8_t2i" | "moss_int8_i2i" | "qwen21_int8_t2i" | "qwen21_int8_i2i":
            return cli.int8_parser(command)
        case "flux_fp8_t2i" | "flux_fp8_i2i":
            parser = cli.flux_parser(command)
        case "krea2_fp8_t2i" | "krea2_fp8_i2i":
            parser = cli.parser(command, "krea2_fp8")
        case "sdxl_t2i" | "sdxl_i2i":
            parser = cli.sdxl_parser(command)
        case "minimax_fp8_t2v" | "minimax_fp8_i2v":
            parser = cli.minimax_parser(command, command.replace("_fp8", "") + ".mp4")
            if command.endswith("_i2v"):
                parser.add_argument("--init-image", "--image", type=Path, required=True, action="append")
        case "depth_map" | "pose_map":
            parser = cli.map_parser(command, command.removesuffix("_map") + ".png")
            if command == "depth_map":
                parser.add_argument("--device", choices=("auto", "cpu", "gpu"), default="auto")
            return parser
        case "canny_edges":
            return cli.canny_parser()
        case "upscale":
            return cli.upscale_parser()
        case _:
            raise SystemExit(f"Unknown sd-core command: {command}")
    if command.endswith("_i2i"):
        cli.image_inputs(parser)
    # Let the daemon choose its preset file unless the caller specified one.
    parser.set_defaults(config=None)
    return parser


def call(script: str, sock: str, port: str, command: str, *args: str) -> None:
    route = command
    parser = command_parser(command)
    parser.prog = f"sd-router {command}"
    fields = vars(parser.parse_args(args))
    output: Path = fields.pop("output")
    if not output.parent.is_dir():
        parser.error("output directory does not exist")
    if fields.get("config"):
        fields["config"] = fields["config"].resolve(strict=True)
    hub_url = os.environ.get("AI_HUB_URL", "").rstrip("/")
    remote_hub = os.environ.get("AI_HUB_REMOTE") == "1"
    if remote_hub and not hub_url:
        raise SystemExit("AI_HUB_REMOTE=1 requires AI_HUB_URL")
    if hub_url and command == "depth_map":
        if fields["device"] != "cpu":
            raise SystemExit("ai-hub depth_map requires --device cpu; use sd-router directly for GPU")
    elif hub_url and command not in {
        "moss_int8_t2i", "moss_int8_i2i", "qwen21_int8_t2i", "qwen21_int8_i2i",
        "flux_fp8_t2i", "flux_fp8_i2i", "krea2_fp8_t2i", "krea2_fp8_i2i",
        "sdxl_t2i", "sdxl_i2i", "minimax_fp8_t2v", "minimax_fp8_i2v",
    }:
        raise SystemExit(f"{command} is not available through ai-hub; use sd-router directly")
    with ExitStack() as stack:
        parts: list[tuple[str, tuple[None, str] | tuple[str, BinaryIO]]] = []
        for name, value in fields.items():
            key = name.replace("_", "-")
            if name in {"image", "images", "init_image"}:
                for path in value if isinstance(value, list) else [value]:
                    parts.append((key, (path.name, stack.enter_context(path.open("rb")))))
            elif value is not None:
                parts.append((key, (None, str(value))))
        parts.append(("output", (None, output.name)))
        if hub_url:
            if not remote_hub:
                hub_command = (
                    os.environ.get("AI_HUB_COMMAND")
                    or shutil.which("ai-hub")
                    or str(Path(script).resolve().parents[3] / "ai-hub/.venv/bin/ai-hub")
                )
                result = subprocess.run([*shlex.split(hub_command), "--ensure-daemon"])
                if result.returncode:
                    raise SystemExit(result.returncode)
            client_context = httpx.Client(base_url=hub_url, timeout=None, trust_env=False)
        else:
            result = subprocess.run(["bash", script, "--socket", sock, "--port", port, "--ensure-daemon"])
            if result.returncode:
                raise SystemExit(result.returncode)
            client_context = httpx.Client(
                transport=httpx.HTTPTransport(uds=sock), timeout=None
            )
        with client_context as client:
            target = f"/{route}" if hub_url else f"http://localhost/{route}"
            with client.stream("POST", target, files=parts) as response:
                if not response.is_success:
                    raise SystemExit(f"HTTP {response.status_code}: {response.read().decode(errors='replace')}")
                if response.headers["content-type"] == "application/zip":
                    output = output.with_suffix(".zip")
                with NamedTemporaryFile(dir=output.parent, delete_on_close=False) as temp:
                    for chunk in response.iter_bytes():
                        temp.write(chunk)
                    temp.close()
                    Path(temp.name).replace(output)
    print(output)


if __name__ == "__main__":
    try:
        call(*sys.argv[1:])
    except (OSError, httpx.HTTPError) as exc:
        raise SystemExit(str(exc)) from exc
