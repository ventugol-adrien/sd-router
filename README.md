# sd-router

One Bash-managed worker serves the 12 [sd-core](../sd-core/README.md) commands
over a private Unix socket and HTTP on `127.0.0.1:7860`. Requests share the
GPU sequentially. The loopback API has no authentication; use a trusted host.

For a separate router environment, run `uv sync --python 3.12 --extra rocm`
from `sd-router/`. The router requests `sd-core[server]>=0.3,<1` and forwards
`rocm` to sd-core. uv uses the editable sibling `../sd-core`, not GitHub tags:
update that checkout and sync again to pick up a newer 0.x release.
To use this environment with `bin/sd-router`, set
`export SD_PYTHON="$PWD/.venv/bin/python"` from `sd-router/`.

Alternatively, from the repository root, use the existing sd-core environment (Python 3.12
or 3.13). Substitute `cuda` for `rocm` as appropriate. Add `--extra spatial`
for map tasks. The launcher needs Linux, Bash, curl, flock and GNU coreutils.

```bash
uv sync --project sd-core --extra rocm --extra server
export PATH="$PWD/sd-router/bin:$PATH"
sd-router --ensure-daemon
sd-router sdxl_t2i --prompt 'A green apple' --seed 42 --output apple.png
curl -f http://127.0.0.1:7860/sdxl_i2i -F prompt='A red apple' \
  -F init-image=@apple.png -F strength=0.5 -o red.png
sd-router --stop-daemon
```

CLI calls auto-start or reuse the worker. `sd-router --help` lists commands;
`sd-router COMMAND --help` lists their arguments. Downloads are written
atomically; batches produce a `.zip` instead of individual files. `GET /health`
returns `PID:port`; `/docs` describes the multipart API.

The daemon keeps the active model family warm for subsequent requests. Switching
to a different model family, upscaling or spatial-map operation releases that
family's cache first. Components that require staged GPU execution keep their
existing stage/offload cycles; reusable weights stay in host memory between
requests and move to the GPU only for their stage. This trades host RAM for
fewer checkpoint loads without keeping all components on VRAM. Stopping the
daemon releases all cached models. To release them while keeping the daemon
running, call `POST /cleanup`:

```bash
curl -f -X POST http://127.0.0.1:7860/cleanup
```

Set `SD_SOCKET` and `SD_PORT` or pass `--socket PATH --port PORT` before the
command. The default socket is `${XDG_RUNTIME_DIR:-/tmp}/sd-router-$UID/shared.sock`.
The same private directory holds per-socket lock, PID and log files.
Use the same socket and port for subsequent calls. Set `SD_PYTHON` to use
another prepared sd-core interpreter.

At startup each INI is chosen independently, in order:

1. `sd-router/.config/presets.ini` and `sd-router/.config/runtime.ini`
   (`SD_ROUTER_CONFIG` overrides this directory; installed wheels default to
   `${XDG_CONFIG_HOME:-$HOME/.config}/sd-router`).
2. `--presets PATH` and `--runtime PATH`, or `SD_PRESETS` and `SD_RUNTIME`.
3. The original sd-core `.config` defaults.

Files are passed through, not merged or copied. `--preset` selects a section;
the generation command's `--config` (HTTP `config`) remains an explicit
per-request preset file override. Stop and restart to change daemon settings
or reload process-wide runtime options.