#!/usr/bin/env python3
"""Draw docs/fase0.svg, docs/fase1.svg and docs/topologia.svg (and PNGs if rsvg-convert exists).

    python3 docs/figures.py

Phase 1 numbers are the valid-round means in README.md
(results/run-f1-1217c.json for 1 and 5 users, results/run-f1-1217e.json for 10).
"""
import os
import shutil
import subprocess
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))

INK = "#191919"
INK2 = "#5f6670"
LINE = "#c9ced6"
PANEL = "#f5f6f8"
POD = "#8a94a3"
GOOD = "#008a17"
FREE = "#f47230"     # categorical slot 2 (validated reference palette)
LIMITED = "#257de0"  # categorical slot 1
FONT = "Helvetica, Arial, sans-serif"


class SVG:
    def __init__(self, w, h):
        self.w, self.h, self.out = w, h, []

    def add(self, s):
        self.out.append(s)

    def rect(self, x, y, w, h, fill="none", stroke="none", rx=8, sw=1.5, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
                 f'stroke="{stroke}" stroke-width="{sw}"{d}/>')

    def text(self, x, y, s, size=16, weight="normal", fill=INK, anchor="start", italic=False):
        st = ' font-style="italic"' if italic else ""
        self.add(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
                 f'text-anchor="{anchor}"{st}>{escape(s)}</text>')

    def lines(self, x, y, rows, size=16, gap=None, **kw):
        gap = gap or round(size * 1.45)
        for i, r in enumerate(rows):
            self.text(x, y + i * gap, r, size=size, **kw)
        return y + len(rows) * gap

    def line(self, x1, y1, x2, y2, stroke=INK2, sw=1.5, arrow=False, dash=None):
        m = ' marker-end="url(#arr)"' if arrow else ""
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{stroke}" '
                 f'stroke-width="{sw}"{m}{d}/>')

    def check(self, x, y, s, size=16):
        self.text(x, y, "✓", size=size + 2, weight="bold", fill=GOOD)
        self.text(x + 24, y, s, size=size)

    def bullet(self, x, y, rows, size=16, gap=None):
        gap = gap or round(size * 1.45)
        self.text(x, y, "•", size=size, fill=INK2)
        return self.lines(x + 16, y, rows, size=size, gap=gap)

    def save(self, name):
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">'
                '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" '
                f'markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{INK2}"/>'
                '</marker></defs>'
                f'<rect width="{self.w}" height="{self.h}" fill="#ffffff"/>')
        path = os.path.join(HERE, name + ".svg")
        with open(path, "w") as f:
            f.write(head + "\n".join(self.out) + "</svg>\n")
        if shutil.which("rsvg-convert"):
            subprocess.run(["rsvg-convert", "-z", "1", "-o", os.path.join(HERE, name + ".png"), path],
                           check=True)
        print("wrote", path)


def panel(s, x, y, w, h, num, title):
    s.rect(x, y, w, h, fill=PANEL, stroke=LINE)
    s.add(f'<circle cx="{x + 30}" cy="{y + 32}" r="15" fill="{INK}"/>')
    s.text(x + 30, y + 38, str(num), size=17, weight="bold", fill="#ffffff", anchor="middle")
    s.text(x + 56, y + 39, title, size=21, weight="bold")


# ---------------------------------------------------------------- Phase 0
def fase0():
    s = SVG(1600, 960)
    s.text(40, 56, "Phase 0 — Can SciNet’s edge controls run, and be measured, on NRP?",
           size=30, weight="bold")
    s.text(40, 88, "Nautilus / NRP Kubernetes, namespace experiment-01 · 2026-12-16/17 · "
           "no admin help, no NRP monitoring", size=18, fill=INK2)

    top, h = 120, 700
    # 1. permission probe
    x, w = 40, 490
    panel(s, x, top, w, h, 1, "Permission probe")
    s.lines(x + 24, top + 80, ["Harvey: limit each flow at the edge with",
                               "Linux tc. Does NRP let a pod do that?"], size=16, fill=INK2)
    s.rect(x + 24, top + 130, w - 48, 150, fill="#ffffff", stroke=POD)
    s.text(x + 40, top + 158, "probe pod  (nicolaka/netshoot)", size=16, weight="bold")
    s.text(x + 40, top + 184, "securityContext: capabilities add [NET_ADMIN]", size=15, fill=INK2)
    s.text(x + 40, top + 208, "landed on dtn-crispie.njedge.net", size=15, fill=INK2)
    s.rect(x + 40, top + 226, 140, 36, fill=PANEL, stroke=POD, rx=5)
    s.text(x + 110, top + 250, "eth0 + tc", size=15, anchor="middle")
    s.line(x + 180, top + 244, x + 300, top + 244, arrow=True)
    s.text(x + 310, top + 250, "egress to the WAN", size=15, fill=INK2)
    y = top + 330
    for c in ["NET_ADMIN accepted by admission",
              "tc qdisc fq maxrate 500mbit on eth0",
              "tc qdisc tbf rate 500mbit on eth0",
              "iperf3 3.20 with -b and --fq-rate"]:
        s.check(x + 24, y, c)
        y += 34
    y += 16
    s.text(x + 24, y, "What it means", size=17, weight="bold")
    y = s.bullet(x + 24, y + 30, ["fq maxrate caps each TCP flow, so one", "cap = one user, even with many users per pod"])
    y = s.bullet(x + 24, y + 8, ["tc on eth0 shapes egress only:", "limit a user at its sender"])
    s.bullet(x + 24, y + 8, ["iperf3 --fq-rate is a fallback that", "needs no privilege"])

    # 2. own telemetry
    x, w = 555, 490
    panel(s, x, top, w, h, 2, "Own telemetry (sidecar)")
    s.lines(x + 24, top + 80, ["NRP’s monitoring is hard to get at, so every",
                               "pod carries its own collector."], size=16, fill=INK2)
    s.rect(x + 24, top + 130, w - 48, 200, fill="#ffffff", stroke=POD)
    s.text(x + 40, top + 158, "client or server pod", size=16, weight="bold")
    s.rect(x + 40, top + 176, 190, 130, fill=PANEL, stroke=POD, rx=5)
    s.text(x + 135, top + 202, "iperf3 container", size=15, weight="bold", anchor="middle")
    s.lines(x + 135, top + 228, ["users u01…u05", "1 port each", "tc fq on eth0"], size=14,
            fill=INK2, anchor="middle", gap=22)
    s.rect(x + 256, top + 176, 186, 130, fill=PANEL, stroke=POD, rx=5)
    s.text(x + 349, top + 202, "collector sidecar", size=15, weight="bold", anchor="middle")
    s.lines(x + 349, top + 228, ["Python stdlib only", "1 sample / s", "→ telemetry.jsonl"], size=14,
            fill=INK2, anchor="middle", gap=22)
    s.line(x + 230, top + 240, x + 256, top + 240, arrow=True)
    s.text(x + 40, top + 322, "shared network + process namespace", size=13, fill=INK2, italic=True)
    rows = [("ss -ti", "cwnd, RTT, retransmits per flow"),
            ("/proc/net/dev", "real bytes on the wire"),
            ("tc -s qdisc", "cap in force? drops, backlog"),
            ("ping 10 Hz", "path RTT vs idle (queueing)"),
            ("cgroup cpu.stat", "CPU use and throttling")]
    y = top + 372
    s.text(x + 24, y, "Source", size=15, weight="bold", fill=INK2)
    s.text(x + 190, y, "What it tells", size=15, weight="bold", fill=INK2)
    s.line(x + 24, y + 10, x + w - 24, y + 10, stroke=LINE)
    y += 38
    for a, b in rows:
        s.text(x + 24, y, a, size=15, weight="bold")
        s.text(x + 190, y, b, size=15)
        y += 32
    s.lines(x + 24, y + 22, ["Edge-only view: a bottleneck inside the WAN is",
                             "inferred from loss and RTT moving together,",
                             "the “partial visibility” case."], size=15, fill=INK2, italic=True)

    # 3. output + decisions
    x, w = 1070, 490
    panel(s, x, top, w, h, 3, "One output format, scale plan")
    bx = x + 24
    for i, (a, b) in enumerate([("iperf3 -J", "per user"), ("telemetry.jsonl", "per pod")]):
        s.rect(bx + i * 225, top + 80, 200, 56, fill="#ffffff", stroke=POD, rx=6)
        s.text(bx + i * 225 + 100, top + 104, a, size=15, weight="bold", anchor="middle")
        s.text(bx + i * 225 + 100, top + 125, b, size=13, fill=INK2, anchor="middle")
        s.line(bx + i * 225 + 100, top + 136, bx + 212, top + 176, arrow=True)
    s.rect(bx + 112, top + 180, 200, 40, fill="#ffffff", stroke=POD, rx=6)
    s.text(bx + 212, top + 206, "lib/nrp_results.py", size=15, weight="bold", anchor="middle")
    s.line(bx + 212, top + 220, bx + 212, top + 248, arrow=True)
    s.rect(bx + 52, top + 252, 320, 56, fill="#ffffff", stroke=POD, rx=6)
    s.text(bx + 212, top + 276, "results/run-<id>.json", size=15, weight="bold", anchor="middle")
    s.text(bx + 212, top + 297, "same records as containerlab-pytest-harness", size=13,
           fill=INK2, anchor="middle")
    y = top + 345
    s.text(bx, y, "Per round", size=17, weight="bold")
    y = s.lines(bx, y + 28, ["goodput · Jain fairness · stability (CoV)",
                             "retransmits · RTT over idle · completion",
                             "flags: CPU-BOUND, condition_ok (cap seen)"], size=15)
    y += 18
    s.text(bx, y, "Decisions (2026-12-17)", size=17, weight="bold")
    y = s.bullet(bx, y + 30, ["Run 1, 5 and 10 users inside normal quota;",
                              "ask NRP for more once there is a model"], size=15)
    y = s.bullet(bx, y + 6, ["Admin message drafted, not sent"], size=15)
    s.bullet(bx, y + 6, ["Up to 5 users per pod pair (CPU fits,",
                         "per-flow cap still per user)"], size=15)

    s.rect(40, 850, 1520, 70, fill="#ffffff", stroke=INK, sw=2)
    s.text(64, 893, "Outcome:", size=19, weight="bold")
    s.text(160, 893, "the control the agent will use (a per-flow cap at the edge) can be applied "
           "and measured on NRP today, with our own tools.", size=19)
    s.save("fase0")


# ---------------------------------------------------------------- Phase 1
DATA = {  # scale: (free, limited)
    "total": {1: (4.57, 3.46), 5: (8.90, 4.91), 10: (9.92, 4.94)},
    "cov": {1: (0.090, 0.094), 5: (0.205, 0.020), 10: (0.253, 0.019)},
    "retr": {1: (80, 13), 5: (647, 24), 10: (1792, 284)},
}


def bars(s, x, y, w, h, title, sub, key, ymax, ticks, fmt):
    s.text(x, y, title, size=18, weight="bold")
    s.text(x, y + 22, sub, size=14, fill=INK2)
    px, pw = x + 44, w - 54
    top, base = y + 50, y + h
    for t in ticks:
        ty = base - (base - top) * t / ymax
        s.line(px, ty, px + pw, ty, stroke="#e6e8ec", sw=1)
        s.text(px - 8, ty + 5, fmt(t, True), size=13, fill=INK2, anchor="end")
    s.line(px, base, px + pw, base, stroke=INK2, sw=1)
    gw = pw / 3
    bw = 30
    for i, n in enumerate((1, 5, 10)):
        cx = px + gw * i + gw / 2
        for j, v in enumerate(DATA[key][n]):
            bx = cx - bw - 1 if j == 0 else cx + 1
            bh = max((base - top) * v / ymax, 2)
            r = min(4, bh / 2)
            col = FREE if j == 0 else LIMITED
            s.add(f'<path d="M{bx},{base} V{base - bh + r} Q{bx},{base - bh} {bx + r},{base - bh} '
                  f'H{bx + bw - r} Q{bx + bw},{base - bh} {bx + bw},{base - bh + r} V{base} Z" fill="{col}"/>')
            s.text(bx + bw / 2, base - bh - 7, fmt(v, False), size=13, anchor="middle")
        s.text(cx, base + 22, f"{n} user" + ("s" if n > 1 else ""), size=14, anchor="middle")


def fase1():
    s = SVG(1600, 1000)
    s.text(40, 56, "Phase 1 — 1, 5 and 10 users on a real WAN: free vs a per-flow cap at the edge",
           size=30, weight="bold")
    s.text(40, 88, "NRP, Salt Lake City → Caltech over Internet2 · RTT 13 ms · 3 repetitions "
           "× 30 s per round · 2026-12-17", size=18, fill=INK2)

    # topology
    ty = 120
    s.rect(40, ty, 470, 330, fill=PANEL, stroke=LINE)
    s.text(60, ty + 34, "Clients — Salt Lake City", size=19, weight="bold")
    s.text(60, ty + 58, "pas.salt.net.internet2.edu", size=14, fill=INK2)
    for i, (users, lab) in enumerate([("u01 … u05", "pod c01"), ("u06 … u10", "pod c02")]):
        py = ty + 80 + i * 120
        s.rect(60, py, 430, 104, fill="#ffffff", stroke=POD, rx=6)
        s.text(76, py + 26, lab, size=15, weight="bold")
        s.text(76, py + 50, f"{users}: iperf3 -c, one port each", size=14)
        s.text(76, py + 72, "+ collector sidecar · 1 CPU", size=14, fill=INK2)
        s.rect(350, py + 20, 124, 66, fill=PANEL, stroke=INK, rx=5, sw=1.5)
        s.text(412, py + 44, "eth0: tc fq", size=14, weight="bold", anchor="middle")
        s.text(412, py + 66, "maxrate / flow", size=13, fill=INK2, anchor="middle")
    s.text(60, ty + 320, "c02 only in the 10-user rounds", size=13, fill=INK2, italic=True)

    s.rect(1090, ty, 470, 330, fill=PANEL, stroke=LINE)
    s.text(1110, ty + 34, "Servers — Caltech", size=19, weight="bold")
    s.text(1110, ty + 58, "k8s-gen4-07.ultralight.org", size=14, fill=INK2)
    for i, (ports, lab) in enumerate([("ports 5201–5205", "pod s01"), ("ports 5206–5210", "pod s02")]):
        py = ty + 80 + i * 120
        s.rect(1110, py, 430, 104, fill="#ffffff", stroke=POD, rx=6)
        s.text(1126, py + 26, lab, size=15, weight="bold")
        s.text(1126, py + 50, f"iperf3 -s on {ports}", size=14)
        s.text(1126, py + 72, "+ collector sidecar · 1 CPU", size=14, fill=INK2)

    # WAN (arrows first, the ellipse covers them)
    for py in (ty + 133, ty + 253):
        s.line(490, py, 1108, py, stroke=INK2, sw=1.5, arrow=True)
    s.add(f'<ellipse cx="800" cy="{ty + 165}" rx="230" ry="92" fill="#ffffff" stroke="{POD}" '
          f'stroke-width="1.5" stroke-dasharray="6 5"/>')
    s.text(800, ty + 140, "Internet2 / NRP WAN", size=19, weight="bold", anchor="middle")
    s.text(800, ty + 166, "RTT 13 ms · shared with others’ traffic", size=15, fill=INK2, anchor="middle")
    s.text(800, ty + 190, "capacity unknown, not ours to see", size=15, fill=INK2, anchor="middle")
    s.text(800, ty + 290, "TCP data, one flow per user", size=14, fill=INK2, anchor="middle")

    # round design
    ry = ty + 360
    s.rect(40, ry, 1520, 96, fill="#ffffff", stroke=LINE)
    s.text(60, ry + 32, "Each repetition, two rounds that differ only in the cap:", size=16, weight="bold")
    s.rect(500, ry + 12, 22, 22, fill=FREE, rx=4)
    s.text(530, ry + 30, "free: fq, no cap", size=16)
    s.rect(700, ry + 12, 22, 22, fill=LIMITED, rx=4)
    s.text(730, ry + 30, "limited: fq maxrate = 5000 / N Mbit/s per user", size=16)
    s.text(60, ry + 66, "Order alternates between repetitions · all users start together "
           "· iperf3 -Z · cap re-set and read back before every round · telemetry confirms "
           "the cap and that no pod hit its CPU limit", size=15, fill=INK2)

    # charts
    cy = ry + 130
    bars(s, 40, cy, 340, 300, "Total throughput", "Gb/s, sum of all users", "total", 12,
         [0, 4, 8, 12], lambda v, t: f"{v:g}" if t else f"{v:.1f}")
    bars(s, 410, cy, 340, 300, "Stability per flow", "CoV of 1-s rate, lower = steadier", "cov", 0.3,
         [0, 0.1, 0.2, 0.3], lambda v, t: f"{v:g}" if t else f"{v:.3f}".lstrip("0"))
    bars(s, 780, cy, 340, 300, "Retransmits", "per round, all users", "retr", 2000,
         [0, 500, 1000, 1500, 2000], lambda v, t: f"{v:,.0f}")

    # findings
    fx, fw = 1150, 410
    s.rect(fx, cy - 10, fw, 330, fill=PANEL, stroke=LINE)
    s.text(fx + 20, cy + 22, "What it shows", size=19, weight="bold")
    y = cy + 56
    for rows in (["Contention starts at 5 users: free", "rounds fill ~9–10 Gb/s but flows", "swing and retransmits grow."],
                 ["The cap makes it fair (Jain 1.00),", "10–13× steadier, 6–27× fewer", "retransmits, at half the total."],
                 ["Ping RTT stayed within ~1 ms of idle:", "loss, not delay, showed contention."],
                 ["One flow alone gets only 3.9–5.1", "Gb/s, not CPU or window: open."]):
        y = s.bullet(fx + 20, y, rows, size=15, gap=21) + 10

    s.text(40, 976, "5 Gb/s total cap was arbitrary; Phase 2 (ramp) looks for the highest cap that stays stable. "
           "Limited, 5 users: 2 of 3 repetitions valid. Means of valid rounds; ranges in README.md.",
           size=14, fill=INK2)
    s.save("fase1")


# ---------------------------------------------------------------- Topology
SITES = {  # name: (lon, lat, label, sub, kind)
    "slc": (-111.9, 40.76, "Salt Lake City", "pas.salt.net.internet2.edu", "client"),
    "cit": (-118.13, 34.15, "Caltech, Pasadena", "k8s-gen4-07.ultralight.org", "server"),
    "den": (-104.99, 39.74, "Denver", "pas.denv.net.internet2.edu", "earlier"),
    "boi": (-116.2, 43.6, "Boise", "", "cand"),
    "mso": (-114.0, 46.87, "Missoula", "", "cand"),
    "phx": (-112.07, 33.45, "Phoenix", "", "cand"),
}


def topologia():
    s = SVG(1600, 960)
    s.text(40, 56, "Topology \u2014 where the flows run, what we control and what we can see",
           size=30, weight="bold")
    s.text(40, 88, "NRP / Nautilus Kubernetes nodes on Internet2 \u00b7 schematic, positions approximate",
           size=18, fill=INK2)

    # left: map schematic
    mx, my, mw, mh = 40, 120, 760, 700
    s.rect(mx, my, mw, mh, fill=PANEL, stroke=LINE)
    s.text(mx + 24, my + 38, "Sites", size=21, weight="bold")

    def xy(lon, lat):
        return (mx + 60 + (lon + 121) / 18 * (mw - 180), my + 90 + (48 - lat) / 16 * (mh - 170))

    P = {k: xy(v[0], v[1]) for k, v in SITES.items()}
    (x1, y1), (x2, y2) = P["slc"], P["cit"]
    s.line(*P["den"], x2 + 8, y2 - 4, stroke=POD, sw=2, dash="7 6")
    s.add(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{INK}" stroke-width="4"/>')
    lx, ly = (x1 + x2) / 2, (y1 + y2) / 2
    lx -= 220
    s.rect(lx - 6, ly - 34, 200, 52, fill="#ffffff", stroke=INK, rx=6)
    s.text(lx + 94, ly - 13, "Phase 1 path", size=15, weight="bold", anchor="middle")
    s.text(lx + 94, ly + 8, "RTT 13 ms \u00b7 1\u201310 users", size=14, fill=INK2, anchor="middle")
    dx, dy = (P["den"][0] + x2) / 2, (P["den"][1] + y2) / 2
    s.text(dx + 10, dy + 34, "test of 15 Dec: RTT 23 ms", size=14, fill=INK2)
    for k, (lon, lat, lab, sub, kind) in SITES.items():
        x, y = P[k]
        if kind == "cand":
            s.add(f'<circle cx="{x}" cy="{y}" r="8" fill="#ffffff" stroke="{POD}" stroke-width="2" '
                  f'stroke-dasharray="3 3"/>')
            s.text(x + 14, y + 5, lab, size=15, fill=INK2)
            continue
        r = 13 if kind != "earlier" else 10
        fill = INK if kind != "earlier" else "#ffffff"
        s.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" stroke="{INK}" stroke-width="2"/>')
        ax = "end" if k == "cit" else "start"
        ox = -20 if k == "cit" else 20
        if k == "slc":
            ox = 20
        s.text(x + ox, y - 8, lab, size=17, weight="bold", anchor=ax)
        s.text(x + ox, y + 14, sub, size=13, fill=INK2, anchor=ax)
    ky = my + mh - 92
    s.add(f'<circle cx="{mx + 34}" cy="{ky}" r="8" fill="{INK}"/>')
    s.text(mx + 52, ky + 5, "used in Phase 1 (clients at Salt Lake, servers at Caltech)", size=14)
    s.add(f'<circle cx="{mx + 34}" cy="{ky + 28}" r="7" fill="#ffffff" stroke="{INK}" stroke-width="2"/>')
    s.text(mx + 52, ky + 33, "earlier single-pair test", size=14)
    s.add(f'<circle cx="{mx + 34}" cy="{ky + 56}" r="7" fill="#ffffff" stroke="{POD}" stroke-width="2" '
          f'stroke-dasharray="3 3"/>')
    s.text(mx + 52, ky + 61, "candidate client sites for spread destinations (not checked yet)", size=14)

    # right: what one flow crosses
    rx, rw = 830, 730
    s.rect(rx, my, rw, mh, fill=PANEL, stroke=LINE)
    s.text(rx + 24, my + 38, "What one flow crosses", size=21, weight="bold")
    bands = [("controlled", "We set the cap here", "#ffffff", INK, 2.5),
             ("observed", "Our sidecars measure here", "#ffffff", POD, 1.5),
             ("hidden", "Not visible to us", PANEL, POD, 1.5)]
    steps = [
        ("Client pod (Salt Lake)", "users u01\u2026u10, one TCP flow and one port each", "observed"),
        ("eth0 of the client pod", "tc fq maxrate: per-flow cap (the agent\u2019s control)", "controlled"),
        ("Node NIC, Salt Lake", "shared with other NRP pods on the node", "hidden"),
        ("Internet2 backbone and regional / campus networks", "shared with others\u2019 traffic, capacity unknown", "hidden"),
        ("Node NIC, Caltech", "shared with other NRP pods on the node", "hidden"),
        ("Server pod (Caltech)", "iperf3 -s, one port per user", "observed"),
    ]
    y = my + 66
    bh, gap = 72, 22
    style = {b[0]: b for b in bands}
    for i, (t, sub, kind) in enumerate(steps):
        _, _, fill, stroke, sw = style[kind]
        dash = "6 5" if kind == "hidden" else None
        s.rect(rx + 24, y, rw - 48, bh, fill=fill, stroke=stroke, sw=sw, rx=6, dash=dash)
        s.text(rx + 44, y + 30, t, size=16, weight="bold", fill=INK if kind != "hidden" else INK2)
        s.text(rx + 44, y + 54, sub, size=14, fill=INK2)
        tag = {"controlled": "CONTROL", "observed": "OBSERVE", "hidden": "HIDDEN"}[kind]
        s.text(rx + rw - 44, y + 30, tag, size=13, weight="bold",
               fill=INK if kind != "hidden" else INK2, anchor="end")
        if i < len(steps) - 1:
            s.line(rx + rw / 2, y + bh, rx + rw / 2, y + bh + gap - 2, arrow=True)
        y += bh + gap
    s.lines(rx + 24, y + 6, ["Pods talk over the NRP pod overlay (10.244.x.x addresses): a traceroute from a pod shows",
                             "one hop between nodes (Denver test, 15 Dec). The WAN route is invisible from inside,",
                             "so a bottleneck there is inferred from retransmits and RTT seen at the two ends."],
            size=14, fill=INK2, italic=True, gap=20)

    s.rect(40, 850, 1520, 70, fill="#ffffff", stroke=INK, sw=2)
    s.text(64, 893, "In short:", size=19, weight="bold")
    s.text(154, 893, "we act only at the sender\u2019s edge and measure at both ends; everything in "
           "between is the \u201cpartial visibility\u201d case.", size=19)
    s.save("topologia")


if __name__ == "__main__":
    fase0()
    fase1()
    topologia()
