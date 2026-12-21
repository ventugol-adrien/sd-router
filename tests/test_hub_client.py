import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.sd_router.client import call, command_parser


class HubClientTests(unittest.TestCase):
    def test_int8_edit_options(self):
        args = ["--prompt", "apple", "--init-image", "a.png"]
        moss = command_parser("moss_int8_i2i").parse_args([*args, "--strength", "0.5"])
        self.assertEqual(moss.strength, 0.5)
        qwen = command_parser("qwen21_int8_i2i").parse_args(
            [*args, "--init-image", "b.png"]
        )
        self.assertEqual(qwen.init_image, [Path("a.png"), Path("b.png")])

    def test_generation_cli_uses_hub_and_sends_registered_preset(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "image.png"
            response = Mock(
                is_success=True,
                headers={"content-type": "image/png"},
                iter_bytes=Mock(return_value=[b"image"]),
            )
            stream = Mock()
            stream.__enter__ = Mock(return_value=response)
            stream.__exit__ = Mock(return_value=False)
            client = Mock()
            client.stream.return_value = stream
            client_context = Mock()
            client_context.__enter__ = Mock(return_value=client)
            client_context.__exit__ = Mock(return_value=False)

            with (
                patch.dict(os.environ, {"AI_HUB_URL": "http://127.0.0.1:7870"}),
                patch(
                    "sd_router.client.subprocess.run", return_value=Mock(returncode=0)
                ) as run,
                patch(
                    "sd_router.client.httpx.Client", return_value=client_context
                ) as http_client,
            ):
                call(
                    str(Path(__file__).resolve().parents[1] / "bin" / "sd-router"),
                    "/unused.sock",
                    "7860",
                    "sdxl_t2i",
                    "--prompt",
                    "apple",
                    "--output",
                    str(output),
                )

            run.assert_called_once()
            http_client.assert_called_once_with(
                base_url="http://127.0.0.1:7870", timeout=None, trust_env=False
            )
            self.assertEqual(client.stream.call_args.args[:2], ("POST", "/sdxl_t2i"))
            parts = client.stream.call_args.kwargs["files"]
            self.assertIn(("preset", (None, "sdxl_juggernaut")), parts)
            self.assertEqual(output.read_bytes(), b"image")

    def test_remote_mode_skips_local_hub_startup(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "image.png"
            response = Mock(
                is_success=True,
                headers={"content-type": "image/png"},
                iter_bytes=Mock(return_value=[b"image"]),
            )
            stream = Mock()
            stream.__enter__ = Mock(return_value=response)
            stream.__exit__ = Mock(return_value=False)
            client = Mock()
            client.stream.return_value = stream
            client_context = Mock()
            client_context.__enter__ = Mock(return_value=client)
            client_context.__exit__ = Mock(return_value=False)

            with (
                patch.dict(
                    os.environ,
                    {
                        "AI_HUB_URL": "https://hub.example.test",
                        "AI_HUB_REMOTE": "1",
                        "AI_HUB_COMMAND": "/missing/local/ai-hub",
                    },
                ),
                patch("sd_router.client.subprocess.run") as run,
                patch("sd_router.client.httpx.Client", return_value=client_context),
            ):
                call(
                    str(Path(__file__).resolve().parents[1] / "bin" / "sd-router"),
                    "/unused.sock",
                    "7860",
                    "sdxl_t2i",
                    "--prompt",
                    "apple",
                    "--output",
                    str(output),
                )

            run.assert_not_called()
            self.assertEqual(client.stream.call_args.args[:2], ("POST", "/sdxl_t2i"))
            self.assertEqual(output.read_bytes(), b"image")


if __name__ == "__main__":
    unittest.main()
