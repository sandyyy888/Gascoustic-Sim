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


def test_engine_session(tmp_path, monkeypatch):
    """Everything the window does: change a setting, rebuild, probes, mistakes, save, open, undo as text."""
    monkeypatch.setenv("GASCOUSTIC_PROJECTS", str(tmp_path))

    async def story(client, port):
        ws = await client.ws_connect("/ws", max_msg_size=0)
        send = lambda cmd, **kw: ws.send_str(json.dumps({"cmd": cmd, **kw}))  # noqa: E731
        kind = lambda t: lambda d: d["type"] == t  # noqa: E731
        model = (await until(ws, kind("model")))["model"]
        p = await until(ws, kind("project"))
        assert p["engine"] and p["mics"] and model["parts"]["cyl1"]["type"] == "cylinder"
        bound = await until(ws, kind("bound"))
        assert bound["pipes"]["exhaust1"]["cells"] and bound["parts"]["ev1"]["area"] > 0
        cap = await until(ws, kind(2))
        assert cap["head"]["snaps"] > 20 and cap["head"]["valves"] == len(bound["valves"])
        # a length: the engine runs on with the new pipe
        await send("param", id="exhaust1", key="length", value="500 mm")
        b2 = await until(ws, kind("bound"))
        assert b2["pipes"]["exhaust1"]["length"] < bound["pipes"]["exhaust1"]["length"]
        # a mistake is explained, and the old machine keeps running
        await send("param", id="cyl1", key="bore", value="9 furlong")
        bad = (await until(ws, lambda d: d["type"] == "problems" and d["items"]))["items"]
        assert bad[0]["id"] == "cyl1" and "furlong" in bad[0]["text"]
        await until(ws, kind(5))
        await send("param", id="cyl1", key="bore", value="96 mm")
        await until(ws, lambda d: d["type"] == "problems" and not d["items"])
        # probes do not need a rebuild
        await send("probe_add", pipe="exhaust1", x=0.2, quantity="mach")
        assert any(i["at"] == {"pipe": "exhaust1", "x": 0.2} and i["quantity"] == "mach" for i in (await until(ws, kind("probes")))["items"])
        await send("probe_add", pipe="nosuch", x=0.2)
        assert "nosuch" in (await until(ws, kind("error")))["text"]
        # save, refuse to overwrite, open again
        await send("save", name="../My: engine")
        name = (await until(ws, kind("saved")))["name"]
        assert [f.name for f in tmp_path.iterdir()] == [f"{name}.yaml"]  # stays inside the folder
        await send("save", name=name)
        assert (await until(ws, kind("error")))["code"] == "exists"
        await send("projects")
        assert (await until(ws, kind("projects")))["items"][0]["source"] == f"saved:{name}"
        await send("load", source=f"saved:{name}")
        assert (await until(ws, kind("model")))["model"]["pipes"]["exhaust1"]["length"] == "500 mm"
        for source in ("/etc/passwd", "saved:../../etc/passwd", "../setup.py"):
            await send("load", source=source)
            assert "there is no" in (await until(ws, kind("error")))["text"]
        # as text
        await send("text")
        text = (await until(ws, kind("text")))["text"]
        await send("apply", text=text.replace("500 mm", "510 mm"))
        assert (await until(ws, kind("model")))["edit"] and (await until(ws, kind("ready")))
        await send("apply", text="parts: [")
        assert (await until(ws, kind("error")))["text"]
        await send("sweep", start=3000, stop=4000, step=1000, rate=16000)
        await until(ws, lambda d: d["type"] == "job" and d["state"] == "done")
        await send("tool", tool="study", args={"factors": ["parts.cyl1.bore=90:96:6 mm"], "at": {"rpm": 4000}})
        assert len((await until(ws, lambda d: d["type"] == "tool" and d["state"] in ("done", "failed")))["result"]["rows"]) == 2

    with_client("single_450", story)


def test_from_an_empty_board_to_a_running_engine():
    async def story(client, port):
        ws = await client.ws_connect("/ws", max_msg_size=0)
        send = lambda cmd, **kw: ws.send_str(json.dumps({"cmd": cmd, **kw}))  # noqa: E731
        await until(ws, lambda d: d["type"] == "ready")
        await send("new")
        await until(ws, lambda d: d["type"] == "model" and d["model"]["parts"] == {})
        await until(ws, lambda d: d["type"] == "ready")
        m = {"parts": {"cyl1": {"type": "cylinder", "at": [0, 0]}, "iv1": {"type": "valve", "at": [-24, -82], "role": "intake"}, "ev1": {"type": "valve", "at": [24, -82], "role": "exhaust", "flip": True},
                       "plug1": {"type": "spark_plug", "at": [0, -80]}, "inj1": {"type": "injector", "at": [-100, -120]}, "crank1": {"type": "crankshaft", "at": [0, 200]}, "dyno1": {"type": "dyno", "at": [160, 200]}},
             "pipes": {"in1": {"from": [-300, -90], "to": "iv1.port", "length": "300 mm", "diameter": "42 mm"}, "ex1": {"from": "ev1.port", "to": [500, -90], "length": "800 mm", "diameter": "40 mm"}},
             "links": [["iv1.seat", "cyl1.head:0.2"], ["ev1.seat", "cyl1.head:0.8"], ["plug1.tip", "cyl1.head:0.5"], ["inj1.tip", "in1@80%"], ["cyl1.crank", "crank1.pins:0.5"], ["crank1.out", "dyno1.shaft"]], "probes": []}
        await send("model", model=m)
        await until(ws, lambda d: d["type"] == "project" and d["engine"])
        assert not [i for i in (await until(ws, lambda d: d["type"] == "problems"))["items"] if i["level"] == "error"]
        head = {}
        for _ in range(400):
            head = (await until(ws, lambda d: d["type"] == 5))["head"]
        assert head["v"][1] > 20  # it pulls: torque in Nm

    with_client("bottle", story)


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
        assert np.all(np.abs(np.diff(t) * h[0]["rate"] - n[1:]) < 1.1e-4 * h[0]["rate"] + 1)  # no sample is missing (times are rounded to 0.1 ms)
        assert abs((t[-1] - t[0]) * h[0]["rate"] - n[1:].sum()) < 1.1e-4 * h[0]["rate"] + 1  # and the error does not add up
        audio = sum(x["na"] for x in h)
        assert abs(audio / 48000 - n.sum() / h[0]["rate"]) < 0.002  # sound and graphs cover the same time
        angle = np.concatenate([np.frombuffer(b["data"], "<f4")[x["na"] + x["n"]:][:x["n"]] for b, x in zip(blocks, h)])
        step = np.diff(angle) % 720
        assert 0 <= angle.min() and angle.max() < 720 and step.min() > 0 and step.max() < 2 * step.mean()
        p = np.concatenate([np.frombuffer(b["data"], "<f4")[x["na"] + 2 * x["n"]:][:x["n"]] for b, x in zip(blocks, h)])
        assert p.max() > 20e5 and angle[p.argmax()] < 60  # cylinder 1 peaks shortly after its top dead centre

    with_client("single_450", story)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
@pytest.mark.parametrize("name", ["scopes", "window", "player"])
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
        assert (await until(ws, lambda d: d["type"] == "project"))["kind"] == "model"

    with_client("2d_collector", story)


def test_page_opened_while_the_solver_is_being_prepared(monkeypatch):
    """The first start takes a minute; a page that opens in the meantime must say so."""
    from gascoustic.gui import live

    monkeypatch.setattr(live.Live, "_build", lambda self, *a, **k: (self.send({"type": "busy", "text": "First start"}), time.sleep(4), (_ for _ in ()).throw(ValueError("stop here"))))

    async def story(client, port):
        await asyncio.sleep(1.0)
        ws = await client.ws_connect("/ws")
        m = await ws.receive(timeout=2.0)
        assert json.loads(m.data)["type"] == "busy"

    with_client("bottle", story)
