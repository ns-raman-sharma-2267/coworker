import asyncio
import os
import socket

import uvicorn

from .app import app


async def serve():
    host = "127.0.0.1"
    requested_port = int(os.environ.get("COWORKER_API_PORT", "8000"))
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((host, requested_port))
    listener.listen(128)
    listener.setblocking(False)

    config = uvicorn.Config(app, host=host, port=listener.getsockname()[1], log_level="info")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started and not task.done():
        await asyncio.sleep(0.02)
    if task.done():
        await task
        return
    print(f"COWORKER_READY:{listener.getsockname()[1]}", flush=True)
    await task


def main():
    asyncio.run(serve())


if __name__ == "__main__":
    main()
