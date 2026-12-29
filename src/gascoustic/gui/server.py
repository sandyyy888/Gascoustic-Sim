"""Local web server for the GUI. Listens on this computer only."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import webbrowser
from importlib import resources
from pathlib import Path

from aiohttp import WSMsgType, web

from .jobs import RenderJob
from .live import Live, open_initial


HOST = web.AppKey("host", str)
CLIENTS = web.AppKey("clients", set)
LIVE = web.AppKey("live", Live)
BUSY = web.AppKey("busy", list)


def _allowed(request):
    """Only pages served by this very server may talk to it: a website open in another tab could
    otherwise reach a local port (cross-site WebSocket, DNS rebinding)."""
    port = request.transport.get_extra_info("sockname")[1]
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
    extra = request.app[HOST]
    if extra not in ("127.0.0.1", "localhost", "::1"):
        hosts.add(request.headers.get("Host", ""))  # the user chose to expose the server
    if request.headers.get("Host") not in hosts:
        return False
    origin = request.headers.get("Origin")
    return origin is None or origin.split("//", 1)[-1] in hosts


@web.middleware
async def guard(request, handler):
    if not _allowed(request):
        raise web.HTTPForbidden(text="This address only serves the Gascoustic window on this computer.")
    resp = await handler(request)
    if not resp.prepared:
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


async def websocket(request):
    ws = web.WebSocketResponse(max_msg_size=8 << 20, heartbeat=20, compress=False)  # same computer: packing only costs time
    await ws.prepare(request)
    app = request.app
    q: asyncio.Queue = asyncio.Queue(maxsize=800)
    app[CLIENTS].add(q)
    live = app[LIVE]
    live.clients = len(app[CLIENTS])

    async def pump():
        while True:
            m = await q.get()
            if isinstance(m, bytes):
                await ws.send_bytes(m)
            else:
                await ws.send_str(json.dumps(m))

    task = asyncio.create_task(pump())
    if app[BUSY]:  # the simulation thread cannot answer while it compiles or prepares something
        q.put_nowait(app[BUSY][-1])
    live.post({"cmd": "hello"})
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                c = json.loads(msg.data)
                if not isinstance(c, dict) or not hasattr(live, "do_" + str(c.get("cmd"))):
                    raise ValueError
            except ValueError:
                continue
            live.post(c)
    finally:
        task.cancel()
        app[CLIENTS].discard(q)
        live.clients = len(app[CLIENTS])
    return ws


def make_app(config=None, host="127.0.0.1"):
    app = web.Application(middlewares=[guard], client_max_size=4 << 20)
    app[HOST], app[CLIENTS], app[BUSY] = host, set(), []
    static = Path(str(resources.files("gascoustic").joinpath("gui", "static")))

    async def index(_):
        return web.FileResponse(static / "index.html")

    async def recording(request):
        if RenderJob.folder is None:
            raise web.HTTPNotFound()
        f = (RenderJob.folder / request.match_info["take"] / request.match_info["name"]).resolve()
        if RenderJob.folder.resolve() not in f.parents or not f.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(f, headers={"Content-Disposition": f'attachment; filename="{f.name}"'} if "download" in request.query else None)

    async def library(_):
        """Every part with its settings, ports and texts: the window builds its sidebar and panels from it."""
        from ..parts.library import export

        return web.json_response(export())

    app.router.add_get("/", index)
    app.router.add_get("/library.json", library)
    app.router.add_get("/ws", websocket)
    app.router.add_get("/recordings/{take}/{name}", recording)
    app.router.add_static("/static/", static)

    async def start(app):
        loop = asyncio.get_running_loop()

        def deliver(m):
            if isinstance(m, dict):
                if m["type"] == "busy":
                    app[BUSY][:] = [m]
                elif m["type"] in ("ready", "error"):
                    app[BUSY].clear()
            for q in list(app[CLIENTS]):
                if q.full():  # a stalled browser tab: drop the oldest data, keep the newest
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                q.put_nowait(m)

        def send(m):
            try:
                loop.call_soon_threadsafe(deliver, m)
            except RuntimeError:  # the server is shutting down
                live.quit = True

        live = app[LIVE] = Live(send)
        live.start()
        open_initial(live, config)

    async def stop(app):
        app[LIVE].quit = True

    app.on_startup.append(start)
    app.on_cleanup.append(stop)
    return app


def open_window(url):
    """Prefer a plain application window (Edge or Chrome in app mode); else a browser tab."""
    names = []
    if sys.platform == "win32":
        for base in filter(None, (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"), os.environ.get("LOCALAPPDATA"))):
            names += [Path(base) / "Microsoft/Edge/Application/msedge.exe", Path(base) / "Google/Chrome/Application/chrome.exe"]
    elif sys.platform == "darwin":
        names += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"), Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]
    else:
        names += [Path(p) for p in map(shutil.which, ("google-chrome", "chromium", "chromium-browser", "microsoft-edge")) if p]
    for n in names:
        if n.exists():
            try:
                subprocess.Popen([str(n), f"--app={url}", "--window-size=1500,950"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except OSError:
                pass
    webbrowser.open(url)


def serve(config=None, host="127.0.0.1", port=8765, open_browser=True):
    import socket

    from ..config import read_text

    sys.setswitchinterval(0.0005)  # the solver must not wait for the threads that only write to the screen
    if config:
        read_text(config)  # a wrong file name should fail here, in the terminal
    for p in range(port, port + 20):  # next free port
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                port = p
                break
    url = f"http://127.0.0.1:{port}/"
    app = make_app(config, host)
    print(f"Gascoustic is running at {url}\nPress Ctrl+C here to stop it.", flush=True)

    async def started(_):
        if open_browser:
            asyncio.get_running_loop().call_later(0.4, open_window, url)

    app.on_startup.append(started)
    web.run_app(app, host=host, port=port, print=None, access_log=None)
    return 0
