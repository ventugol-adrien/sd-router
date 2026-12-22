import asyncio
import os
import socket
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.responses import PlainTextResponse
from sd_core.server import router
from sd_core.core.model_cache import clear_model_cache


def serve(path: Path, port: int) -> None:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            clear_model_cache()
            # Uvicorn replays SIGTERM after lifespan shutdown, before run() returns.
            remove_socket()

    def remove_socket() -> None:
        if path.is_socket() and os.path.samestat(path.lstat(), identity):
            path.unlink()

    app = FastAPI(title="sd-router", lifespan=lifespan)
    gpu = asyncio.Lock()
    cpu_depth = asyncio.Lock()

    async def serialize(request: Request) -> AsyncIterator[None]:
        lock = cpu_depth if request.url.path == "/depth_map/cpu" else gpu
        async with lock:
            yield

    @app.get("/health", response_class=PlainTextResponse)
    async def health() -> str:
        return f"{os.getpid()}:{port}"

    app.include_router(router, dependencies=[Depends(serialize)])
    with socket.create_server(("127.0.0.1", port)) as tcp, socket.socket(socket.AF_UNIX) as unix:
        if path.is_socket() and not path.is_symlink():
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(1)
                try:
                    probe.connect(str(path))
                except ConnectionRefusedError:
                    path.unlink()
                else:
                    raise SystemExit(f"Socket already in use: {path}")
        unix.bind(str(path))
        identity = path.stat()
        try:
            unix.listen()
            server = uvicorn.Server(uvicorn.Config(app, proxy_headers=False))
            server.run(sockets=[unix, tcp])
        finally:
            remove_socket()


if __name__ == "__main__":
    serve(Path(sys.argv[1]), int(sys.argv[2]))
