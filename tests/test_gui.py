"""The local server and the simulation thread, driven the way the page does it."""
import asyncio
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

from gascoustic.gui.server import make_app


def with_client(config, story):
    async def go():
        server = TestServer(make_app(config), host="127.0.0.1")
        await server.start_server()
        client = TestClient(server)
        try:
            await asyncio.wait_for(story(client, server.port), 150)
        finally:
            await client.close()

    asyncio.run(go())


async def until(ws, want, seen=None):
    while True:
        m = await ws.receive()
        if isinstance(m.data, bytes):
            kind, n = struct.unpack("<II", m.data[:8])
            d = {"type": kind, "head": json.loads(m.data[8:8 + n]), "size": len(m.data), "data": m.data[8 + n:]}
        else:
            d = json.loads(m.data)
        if seen is not None:
            seen.append(d["type"])
        if want(d):
            return d


def test_strangers_are_refused():
    async def story(client, port):
        assert (await client.get("/")).status == 200
        assert (await client.get("/", headers={"Host": "evil.example"})).status == 403
        assert (await client.get("/ws", headers={"Origin": "http://evil.example"})).status == 403
        assert (await client.get("/recordings/take_1/..%2f..%2fsecret")).status == 404

    with_client("bottle", story)


def test_engine_session():
    async def story(client, port):
        ws = await client.ws_connect("/ws")
        send = lambda cmd, **kw: ws.send_str(json.dumps({"cmd": cmd, **kw}))  # noqa: E731
        p = await until(ws, lambda d: d["type"] == "project")
        assert p["kind"] == "engine" and p["pipes"] and p["mics"]
        cap = await until(ws, lambda d: d["type"] == 2)
        assert cap["head"]["snaps"] > 20
        await send("probe_add", pipe="exhaust1", x=0.2, quantity="mach")
        text = await until(ws, lambda d: d["type"] == "text")
        assert 'pipe: "exhaust1", x: 200.0 mm, quantity: mach' in text["text"]
        await send("probe_add", pipe="nosuch", x=0.2)
        assert "nosuch" in (await until(ws, lambda d: d["type"] == "error"))["text"]
        await send("apply", text="engine: {boore: 1}")
        assert (await until(ws, lambda d: d["type"] == "error"))["text"]
        await send("restart")
        q = await until(ws, lambda d: d["type"] == "probes")
        assert "probe1" in [i["id"] for i in q["items"]]
        await send("sweep", start=3000, stop=4000, step=1000, rate=16000)
        await until(ws, lambda d: d["type"] == "job" and d["state"] == "done")

    with_client("single_450", story)


def test_stream_is_complete_and_fast():
    """The graphs get every sample of every probe, at least 120 times per second, without gaps."""
    async def story(client, port):
        ws = await client.ws_connect("/ws")
        first = await until(ws, lambda d: d["type"] == 5)
        assert first["head"]["np"] == 4 and first["head"]["angle"] == 1 and first["head"]["period"] == 720
        t0, blocks = time.monotonic(), []
        while time.monotonic() - t0 < 2.0:
            blocks.append(await until(ws, lambda d: d["type"] == 5))
        h = [b["head"] for b in blocks]
        assert len(h) / 2.0 > 120  # sets of fresh data per second
        t = np.array([x["t"] for x in h])
        n = np.array([x["n"] for x in h])
        assert np.all(np.abs(np.diff(t) * h[0]["rate"] - n[1:]) < 3)  # no sample is missing (times are rounded to 0.1 ms)
        audio = sum(x["na"] for x in h)
        assert abs(audio / 48000 - n.sum() / h[0]["rate"]) < 0.002  # sound and graphs cover the same time
        angle = np.concatenate([np.frombuffer(b["data"], "<f4")[x["na"] + x["n"]:][:x["n"]] for b, x in zip(blocks, h)])
        step = np.diff(angle) % 720
        assert 0 <= angle.min() and angle.max() < 720 and step.min() > 0 and step.max() < 2 * step.mean()
        p = np.concatenate([np.frombuffer(b["data"], "<f4")[x["na"] + 2 * x["n"]:][:x["n"]] for b, x in zip(blocks, h)])
        assert p.max() > 20e5 and angle[p.argmax()] < 60  # cylinder 1 peaks shortly after its top dead centre

    with_client("single_450", story)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
@pytest.mark.parametrize("name", ["scopes", "window"])
def test_window_modules(name):
    """The graphs and the document behind the drawing board, tested without a browser."""
    js = Path(__file__).with_name("js") / f"{name}.test.mjs"
    r = subprocess.run(["node", "--test", str(js)], capture_output=True, text=True, timeout=120, env=os.environ | {"PYTHON": sys.executable})
    assert r.returncode == 0, r.stdout[-3000:]


def test_page_opened_during_a_pause():
    async def story(client, port):
        a = await client.ws_connect("/ws")
        await until(a, lambda d: d["type"] == 2)
        await a.send_str(json.dumps({"cmd": "pause", "value": True}))
        await until(a, lambda d: d["type"] == "paused" and d["value"])
        b = await client.ws_connect("/ws")
        assert (await until(b, lambda d: d["type"] == "paused"))["value"] is True
        assert (await until(b, lambda d: d["type"] == 2))["head"]["snaps"] > 20

    with_client("bottle", story)


def test_field_session():
    async def story(client, port):
        ws = await client.ws_connect("/ws")
        send = lambda cmd, **kw: ws.send_str(json.dumps({"cmd": cmd, **kw}))  # noqa: E731
        p = await until(ws, lambda d: d["type"] == "project")
        f = p["field"]
        assert p["kind"] == "field" and f["nx"] * f["ny"] > 1000
        pic = await until(ws, lambda d: d["type"] == 4)
        assert pic["size"] > f["nx"] * f["ny"]
        data = await until(ws, lambda d: d["type"] == 5)
        assert data["head"]["field"] == 1 and data["head"]["np"] == len(data["head"]["ids"]) > 0
        await send("field", op="view", value="schlieren")
        assert (await until(ws, lambda d: d["type"] == 4 and d["head"]["view"] == "schlieren"))
        await send("field", op="wall", points=[[0.3, -0.02], [0.3, 0.02]], width=0.004, solid=True, begin=True)
        await send("field", op="wall_end")
        assert "strokes:" in (await until(ws, lambda d: d["type"] == "text"))["text"]
        await send("probe_add", x=0.3, y=0.0, quantity="sound")  # into the new wall
        assert "wall" in (await until(ws, lambda d: d["type"] == "error"))["text"]
        await send("load", source="bottle")
        assert (await until(ws, lambda d: d["type"] == "project"))["kind"] == "network"

    with_client("2d_collector", story)
