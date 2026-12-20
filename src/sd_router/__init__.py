import os
import sys
from pathlib import Path


def main() -> None:
    script = Path(__file__).with_name("daemon.sh")
    root = script.parents[2]
    if (root / "bin" / "sd-router").is_file() and (root / "pyproject.toml").is_file():
        os.environ.setdefault("SD_ROUTER_CONFIG", str(root / ".config"))
    os.environ["SD_PYTHON"] = sys.executable
    os.execlp("bash", "bash", str(script), *sys.argv[1:])
