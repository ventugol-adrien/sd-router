# sd-router

One Bash-managed worker serves the 12 [sd-core](../sd-core/README.md) commands
over a private Unix socket and HTTP on `127.0.0.1:7860`. Requests share the
GPU sequentially. The loopback API has no authentication; use a trusted host.

For a lightweight remote client, install the release wheels directly. `uv`
requires the `sd-models` URL as an explicit requirement, so pass it with
`--with`. This does not install sd-core, PyTorch or GPU libraries:

```bash
uv tool install --python 3.12 \
  --with 'sd-models @ https://github.com/ventugol-adrien/sd-models/releases/download/v0.6.0/sd_models-0.6.0-py3-none-any.whl' \
  'https://github.com/ventugol-adrien/sd-router/releases/download/v0.6.0/sd_router-0.6.0-py3-none-any.whl'
```

Alternatively, from a checkout, install the client as an editable
tool. The `--with` URL must match the one in `pyproject.toml`. Unlike
`uv sync`, this does not resolve the inference host's optional ROCm wheels.

```bash
uv tool install --python 3.12 --editable . \
  --with 'sd-models @ https://github.com/ventugol-adrien/sd-models/releases/download/v0.6.0/sd_models-0.6.0-py3-none-any.whl'
```

For either installation, configure the remote hub:

```bash
export AI_HUB_URL=https://ai-hub.example.ts.net
export AI_HUB_REMOTE=1
```

For a local inference server, install a backend extra instead:
`uv sync --project sd-router --python 3.12 --extra rocm` (or `--extra cuda`).
The router installs the `sd-models` and `sd-core` wheels from their GitHub
releases. The current wheel URLs are pinned in `pyproject.toml`; update those
URLs and regenerate `uv.lock` when adopting newer releases.

If you keep a separate sd-core environment instead of installing its server
extra into `sd-router/.venv`, point the launcher at that interpreter explicitly:

```bash
export SD_PYTHON="$PWD/sd-core/.venv/bin/python"
```

The launcher otherwise finds the `sd-core` distribution in the current
`sd-router/.venv` and uses that environment's Python. It needs Linux, Bash,
curl, find, flock and GNU coreutils.

```bash
uv sync --project sd-core --extra rocm --extra server
export PATH="$PWD/sd-router/bin:$PATH"
sd-router --ensure-daemon
sd-router sdxl_t2i --prompt 'A green apple' --seed 42 --output apple.png
sd-router moss_int8_i2i --init-image apple.png --strength 0.5 --prompt 'A watercolor apple'
sd-router qwen21_int8_i2i --init-image apple.png --prompt 'Make the apple green'
curl -f http://127.0.0.1:7860/sdxl_i2i -F prompt='A red apple' \
  -F init-image=@apple.png -F strength=0.5 -o red.png
sd-router --stop-daemon
```

CLI calls auto-start or reuse the worker. `sd-router --help` lists commands;
`sd-router COMMAND --help` lists their arguments. Downloads are written
atomically; batches produce a `.zip` instead of individual files. `GET /health`
returns `PID:port`; `/docs` describes the multipart API.

To use the CLI from another machine through a remotely managed ai-hub, set:

```bash
export AI_HUB_URL=https://ai-hub.example.ts.net
export AI_HUB_REMOTE=1
sd-router flux_fp8_t2i --prompt 'A green apple' --seed 42 --output apple.png
```

The client uploads input files and downloads generated outputs over HTTP; the
remote host does not need to share the client's filesystem. Remote mode skips
local daemon startup. `sd-router --ensure-daemon` checks the remote hub health;
`--stop-daemon` is rejected because the remote service lifecycle belongs to
the server. Without `AI_HUB_REMOTE=1`, existing local daemon behavior is
unchanged.

With `cpu_allow: [depth_map]` in AI Hub's routing.yaml,
`sd-router depth_map input.png --device cpu` runs on the
worker CPU alongside GPU work without evicting cached models. The worker
serializes these requests separately and releases the estimator after each
request. Auto and GPU depth require direct access.

The daemon keeps the active model family warm for subsequent requests. Switching
to a different model family, upscaling or a non-CPU spatial map releases that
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