"""Place the pipes of a free network on the drawing board, true to scale.

The longest run becomes a horizontal line, everything else branches off above and below it.
Engines bring their own schematic and are left alone.
"""
from __future__ import annotations

from ..net import layout as L


def arrange(net):
    if not net.pipes:
        for i, (n, d) in enumerate(net.nodes.items()):
            if d["kind"] == L.N_VOLUME and not d.get("pos"):
                w = d["V"] ** (1 / 3)
                d["pos"], d["size"] = [i * 2.5 * w, 0.0], [w, 1.3 * w]
        return
    if all(p.path for p in net.pipes):
        return

    def key(p, e, side):
        k = net.nodes[e.node]["kind"]
        return f"{p.id}/{side}" if k in (L.N_WALL, L.N_ATMOSPHERE) else e.node

    ends = {p.id: (key(p, p.a, "a"), key(p, p.b, "b")) for p in net.pipes}
    adj: dict = {}
    for p in net.pipes:
        a, b = ends[p.id]
        adj.setdefault(a, []).append((p, b))
        adj.setdefault(b, []).append((p, a))

    def farthest(start):
        best, seen, stack = (0.0, [start], []), {start}, [(start, 0.0, [start], [])]
        while stack:
            n, d, nodes, pipes = stack.pop()
            if d >= best[0]:
                best = (d, nodes, pipes)
            for p, m in adj[n]:
                if m not in seen:
                    seen.add(m)
                    stack.append((m, d + p.length, nodes + [m], pipes + [p]))
        return best

    pos: dict = {}
    placed = set()
    base = 0.0
    while len(placed) < len(net.pipes):
        first = next(p for p in net.pipes if p.id not in placed)
        _, nodes, _ = farthest(ends[first.id][0])
        _, nodes, run = farthest(nodes[-1])
        a0 = ends[run[0].id][0]
        if nodes[0] != a0:  # draw the run in the direction in which its first pipe was described
            nodes, run = nodes[::-1], run[::-1]
        widest = max(d for p in net.pipes for _, d in p.profile)
        x = 0.0
        pos[nodes[0]] = (0.0, base)
        for p, m in zip(run, nodes[1:]):
            q = [[x, base], [x + p.length, base]]
            x += p.length
            pos[m] = (x, base)
            p.path = q if ends[p.id][1] == m else q[::-1]
            placed.add(p.id)
        side = -1
        stack = [n for n in nodes]
        low = base
        while stack:
            n = stack.pop(0)
            for p, m in adj.get(n, []):
                if p.id in placed:
                    continue
                x0, y0 = pos[n]
                y1 = y0 + side * p.length
                q = [[x0, y0], [x0, y1]]
                p.path = q if ends[p.id][0] == n else q[::-1]
                pos[m] = (x0, y1)
                low = max(low, y1)
                placed.add(p.id)
                stack.append(m)
                side = -side
        base = low + 4 * widest
    for n, d in net.nodes.items():
        if n in pos and not d.get("pos"):
            d["pos"] = list(pos[n])
        if d["kind"] == L.N_VOLUME and not d.get("size"):
            w = min(d["V"] ** (1 / 3), 0.5)
            d["size"] = [w, w]
            d.setdefault("pos", [0.0, 0.0])
            d["pos"] = d["pos"] or [0.0, 0.0]
