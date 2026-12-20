import os
import socket
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from PIL import Image

LAUNCHER = Path(__file__).resolve().parents[1] / "bin" / "sd-router"


class DaemonTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.sock = self.root / "shared.sock"
        with socket.create_server(("127.0.0.1", 0)) as listener:
            port = listener.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.env = dict(
            os.environ, SD_PYTHON=sys.executable, SD_SOCKET=str(self.sock),
            SD_PORT=str(port), XDG_RUNTIME_DIR=str(self.root),
            SD_ROUTER_CONFIG=str(self.root), SD_PRESETS=str(self.root / "missing.ini"),
            SD_RUNTIME=str(self.root / "missing-runtime.ini"),
        )
        self.addCleanup(self.invoke, "--stop-daemon")

    def invoke(self, *args: str) -> None:
        subprocess.run([LAUNCHER, *args], cwd=self.root, env=self.env, check=True, timeout=45)

    def test_shared_worker_and_local_configuration(self):
        (self.root / "runtime.ini").write_text("[rocm]\ntunableop = false\n")
        (self.root / "presets.ini").write_text(
            "[local]\nfamily=sdxl\nmodel=test\nmodel_path=unused\n"
            "width=64\nheight=32\nsteps=2\ncfg=1\nbatch_size=1\nstrength=0\n"
        )
        Image.new("RGB", (32, 32), "blue").save(self.root / "input.png")
        with socket.socket(socket.AF_UNIX) as stale:
            stale.bind(str(self.sock))
        self.invoke("sdxl_i2i", "--preset", "local", "--prompt", "test",
                    "--init-image", "input.png", "--output", "edited.png")
        with Image.open(self.root / "edited.png") as image:
            self.assertEqual(image.size, (64, 32))
        with httpx.Client(base_url=self.url, trust_env=False) as http:
            health = http.get("/health").raise_for_status().text
            self.invoke("--ensure-daemon")
            with httpx.Client(transport=httpx.HTTPTransport(uds=str(self.sock))) as local:
                self.assertEqual(local.get("http://localhost/health").text, health)
            self.assertEqual(http.get("/health").text, health)
            result = http.post("/sdxl_i2i", data={"preset": "local", "prompt": "test"},
                               files={"init-image": (self.root / "input.png").read_bytes()})
            self.assertEqual(result.raise_for_status().content, (self.root / "edited.png").read_bytes())
        self.invoke("--stop-daemon")
        self.assertFalse(self.sock.exists())

    def test_remote_lifecycle_never_starts_or_stops_local_worker(self):
        env = self.env | {
            "AI_HUB_URL": "http://127.0.0.1:1",
            "AI_HUB_REMOTE": "1",
        }
        ensure = subprocess.run(
            [LAUNCHER, "--ensure-daemon"],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertNotEqual(ensure.returncode, 0)
        self.assertIn("Remote ai-hub health check failed", ensure.stderr)
        self.assertFalse(self.sock.exists())

        stop = subprocess.run(
            [LAUNCHER, "--stop-daemon"],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertNotEqual(stop.returncode, 0)
        self.assertIn("Cannot stop a remote ai-hub", stop.stderr)
        self.assertFalse(self.sock.exists())
