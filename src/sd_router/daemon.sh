#!/usr/bin/env bash
# Shared by the source launcher and the installed console script.
set -euo pipefail
umask 077

die() { printf '[sd-router] %s\n' "$*" >&2; exit 1; }
usage() {
    cat <<'EOF'
Usage: sd-router [options] COMMAND [sd-core arguments]
       sd-router [options] --ensure-daemon | --stop-daemon
  --socket PATH     Shared Unix socket (SD_SOCKET)
  --port PORT       HTTP on 127.0.0.1 (SD_PORT, default 7860)
  --presets PATH    Fallback presets.ini (SD_PRESETS)
  --runtime PATH    Fallback runtime.ini (SD_RUNTIME)
Commands: flux_fp8_t2i, flux_fp8_i2i, krea2_fp8_t2i, krea2_fp8_i2i,
          moss_int8_t2i, moss_int8_i2i, qwen21_int8_t2i, qwen21_int8_i2i,
          sdxl_t2i, sdxl_i2i, minimax_fp8_t2v, minimax_fp8_i2v,
          upscale, depth_map, canny_edges, pose_map
Use COMMAND --help for command options. Calls start or reuse the daemon.
EOF
}

run=${XDG_RUNTIME_DIR:-/tmp}/sd-router-$UID
sock=${SD_SOCKET:-$run/shared.sock}
port=${SD_PORT:-7860}
mode=call
while (($#)); do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        --ensure-daemon|--stop-daemon)
            [[ $mode == call ]] || die "Choose one daemon action"
            mode=$1; shift ;;
        --socket|--port|--presets|--runtime)
            [[ -n ${2:-} ]] || die "Missing value for $1"
            case "$1" in
                --socket) sock=$2 ;;
                --port) port=$2 ;;
                --presets) export SD_PRESETS=$2 ;;
                --runtime) export SD_RUNTIME=$2 ;;
            esac
            shift 2 ;;
        -*) die "Unknown option: $1" ;;
        *) break ;;
    esac
done
[[ $port =~ ^[1-9][0-9]{0,4}$ ]] && ((port <= 65535)) || die "Invalid port: $port"
[[ $mode == call || $# == 0 ]] || die "Daemon actions take no command"
if [[ ${AI_HUB_REMOTE:-} == 1 ]]; then
    [[ -n ${AI_HUB_URL:-} ]] || die "AI_HUB_REMOTE=1 requires AI_HUB_URL"
    case "$mode" in
        --stop-daemon) die "Cannot stop a remote ai-hub; manage its service on the server" ;;
        --ensure-daemon)
            curl --noproxy '*' --fail --silent --show-error --max-time 5 \
                "${AI_HUB_URL%/}/health" >/dev/null ||
                die "Remote ai-hub health check failed at ${AI_HUB_URL%/}"
            exit 0
            ;;
    esac
fi
[[ ! -L $sock ]] || die "Refusing symlink socket: $sock"
sock=$(realpath -m -- "$sock")
if [[ $mode == call ]]; then
    (($#)) || { usage >&2; exit 2; }
    exec "$SD_PYTHON" -m sd_router.client "$0" "$sock" "$port" "$@"
fi

mkdir -p -m 700 -- "$run"
[[ ! -L $run && -O $run && $(stat -c %a "$run") == 700 ]] || die "Unsafe runtime directory: $run"
key=$(printf %s "$sock" | sha256sum)
base=$run/${key%% *}
exec 9>"$base.lock"
flock -x 9
pid=
if [[ -f $base.pid ]]; then read -r pid <"$base.pid" || pid=; fi
tracked() {
    [[ $pid =~ ^[1-9][0-9]*$ && -r /proc/$pid/cmdline ]] || return 1
    local -a cmd
    mapfile -d '' -t cmd <"/proc/$pid/cmdline" || return 1
    [[ ${cmd[1]:-} == -m && ${cmd[2]:-} == sd_router.worker && ${cmd[3]:-} == "$sock" ]]
}
healthy() {
    [[ -S $sock ]] && [[ $(curl --noproxy '*' -fs --max-time 1 --unix-socket "$sock" \
        http://localhost/health) == "$pid:$port" ]]
}
if [[ $mode == --stop-daemon ]]; then
    if tracked; then
        kill -TERM "$pid"
        for _ in {1..300}; do tracked || break; sleep .1; done
        if tracked; then die "Still stopping PID $pid; check $base.log"; fi
    fi
    rm -f -- "$base.pid"
    exit 0
fi

config=${SD_ROUTER_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/sd-router}
if [[ -f $config/presets.ini ]]; then SD_PRESETS=$config/presets.ini; fi
if [[ -f $config/runtime.ini ]]; then SD_RUNTIME=$config/runtime.ini; fi
for file in "${SD_PRESETS:-}" "${SD_RUNTIME:-}"; do
    [[ -z $file || ( -f $file && -r $file ) ]] || die "Cannot read $file"
done
if [[ -n ${SD_PRESETS:-} ]]; then export SD_PRESETS="$(realpath -- "$SD_PRESETS")"; fi
if [[ -n ${SD_RUNTIME:-} ]]; then export SD_RUNTIME="$(realpath -- "$SD_RUNTIME")"; fi
if tracked; then
    healthy || die "PID $pid is not ready on the requested port; check $base.log or --stop-daemon"
    echo "[sd-router] reused PID $pid" >&2
    exit 0
fi

nohup "$SD_PYTHON" -m sd_router.worker "$sock" "$port" 9>&- >"$base.log" 2>&1 </dev/null &
pid=$!
printf '%s\n' "$pid" >"$base.pid"
for _ in {1..300}; do
    if healthy; then
        echo "[sd-router] ready PID $pid at $sock and http://127.0.0.1:$port" >&2
        exit 0
    fi
    kill -0 "$pid" 2>/dev/null || break
    sleep .1
done
if tracked; then kill -TERM "$pid"; fi
wait "$pid" || true
rm -f -- "$base.pid"
tail -n 8 "$base.log" >&2
die "Startup failed; see $base.log"