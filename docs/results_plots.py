#!/usr/bin/env python3
"""Phase 1 result charts from results/*.json -> docs/resultados/*.png

    python3 docs/results_plots.py

Uses only valid rounds: condition_ok and no failed users. Excluded runs
(*.INVALID-*, *.CPU-THROTTLED-*) are not read.
"""
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "resultados")
FILES = ["results/run-f1-1217c.json", "results/run-f1-1217e.json"]
FREE, LIMITED = "#f47230", "#257de0"
INK, INK2, GRID = "#191919", "#5f6670", "#e6e8ec"
COL = {"free": FREE, "limited": LIMITED}
LAB = {"free": "free (no cap)", "limited": "limited (fq maxrate per user)"}
SCALES = (1, 5, 10)

plt.rcParams.update({
    "font.family": "Helvetica", "font.size": 11, "axes.edgecolor": INK2, "axes.labelcolor": INK,
    "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.axisbelow": True, "axes.titleweight": "bold", "axes.titlesize": 12, "axes.titlelocation": "left",
    "figure.dpi": 150, "savefig.bbox": "tight", "legend.frameon": False,
})


def load():
    rounds = []
    for f in FILES:
        for r in json.load(open(os.path.join(ROOT, f))):
            a = r.get("aggregate", {})
            if not a.get("condition_ok") or a.get("failed"):
                continue
            n, mode = r["kind"].split("-")
            rounds.append(dict(n=int(n[1:]), mode=mode, rep=int(r["meta"]["rep"]),
                               rate=int(r["meta"]["rate_mbit_per_user"]), agg=a, runs=r["runs"]))
    return rounds


def pick(rounds, n, mode):
    return sorted((r for r in rounds if r["n"] == n and r["mode"] == mode), key=lambda r: r["rep"])


def title(fig, t, sub):
    h = fig.get_figheight()
    fig.text(0.01, 1 + 0.62 / h, t, fontsize=15, fontweight="bold", color=INK, ha="left")
    fig.text(0.01, 1 + 0.25 / h, sub, fontsize=11, color=INK2, ha="left")


def save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    p = os.path.join(OUT, name)
    fig.savefig(p, facecolor="white")
    plt.close(fig)
    print("wrote", p)


def series(rounds):
    """1-s throughput of every user, rep 2 of each scale (valid for all six cells)."""
    fig, axes = plt.subplots(3, 2, figsize=(12, 9), sharex=True)
    for i, n in enumerate(SCALES):
        ymax = 0
        for j, mode in enumerate(("free", "limited")):
            ax = axes[i][j]
            r = next(x for x in pick(rounds, n, mode) if x["rep"] == 2)
            for u in r["runs"]:
                s = u["series_mbps"]
                ax.plot(range(1, len(s) + 1), [v / 1000 for v in s], color=COL[mode], lw=1.2, alpha=0.85)
                ymax = max(ymax, max(s) / 1000)
            if mode == "limited":
                ax.axhline(r["rate"] / 1000, color=INK2, lw=1, ls="--")
                ax.text(29.5, r["rate"] / 1000, f" cap {r['rate']} Mb/s", va="bottom", ha="right",
                        fontsize=9, color=INK2)
            a = r["agg"]
            ax.set_title(f"{n} user{'s' if n > 1 else ''} · {mode}   "
                         f"total {a['total_goodput_mbps'] / 1000:.2f} Gb/s · CoV {a['cov_median']:.3f} · "
                         f"retr {a['retransmits']}", fontsize=11)
            if j == 0:
                ax.set_ylabel("Gb/s per user")
        for ax in axes[i]:
            ax.set_ylim(0, ymax * 1.12)
    for ax in axes[-1]:
        ax.set_xlabel("seconds (first 2 s, slow start, left out)")
    title(fig, "Each user's throughput, second by second",
          "One line per user, repetition 2 of each scale. Free: flows swing and trade bandwidth; "
          "limited: each flow sits flat at its cap.")
    fig.tight_layout()
    save(fig, "f1-series.png")


def per_user(rounds):
    """Goodput of every user in every valid repetition."""
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.6))
    for ax, n in zip(axes, SCALES):
        for k, mode in enumerate(("free", "limited")):
            rs = pick(rounds, n, mode)
            for ri, r in enumerate(rs):
                ys = [u["goodput_mbps"] / 1000 for u in r["runs"]]
                xs = [k + (ri - 1) * 0.22 + (ui - (len(ys) - 1) / 2) * 0.016 for ui in range(len(ys))]
                ax.scatter(xs, ys, s=22, color=COL[mode], alpha=0.85, linewidth=0, zorder=3)
            js = [r["agg"]["jain"] for r in rs]
            ax.text(k, -0.12, f"Jain {min(js):.2f}–{max(js):.2f}" if min(js) != max(js) else f"Jain {js[0]:.2f}",
                    transform=ax.get_xaxis_transform(), ha="center", fontsize=9, color=INK2)
        ax.set_xticks([0, 1], ["free", "limited"])
        ax.set_xlim(-0.6, 1.6)
        ax.set_ylim(0, None)
        ax.set_title(f"{n} user{'s' if n > 1 else ''}")
    axes[0].set_ylabel("goodput per user, Gb/s")
    title(fig, "How evenly users share the path",
          "Each dot is one user in one repetition (repetitions side by side). "
          "Limited, 5 users: 2 valid repetitions.")
    fig.tight_layout()
    save(fig, "f1-per-user.png")


def per_round(rounds):
    """Total, retransmits and RTT over idle per round: the contention signals."""
    metrics = [("total_goodput_mbps", "Total throughput, Gb/s", 1 / 1000),
               ("retransmits", "Retransmits per round", 1),
               ("rtt_inflation_ms_median", "Ping RTT over idle path, ms", 1)]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.4))
    for ax, (key, name, f) in zip(axes, metrics):
        for k, mode in enumerate(("free", "limited")):
            xs, ys, mx, my = [], [], [], []
            for i, n in enumerate(SCALES):
                vals = [r["agg"][key] * f for r in pick(rounds, n, mode)]
                xs += [i + (k - 0.5) * 0.22] * len(vals)
                ys += vals
                mx.append(i + (k - 0.5) * 0.22)
                my.append(sum(vals) / len(vals))
            ax.plot(mx, my, color=COL[mode], lw=2, zorder=2)
            ax.scatter(xs, ys, s=30, color=COL[mode], edgecolor="white", linewidth=0.8, zorder=3,
                       label=LAB[mode])
        ax.set_xticks(range(3), [f"{n} user{'s' if n > 1 else ''}" for n in SCALES])
        ax.set_title(name)
        if key == "rtt_inflation_ms_median":
            ax.set_ylim(-2, 5)
            ax.axhline(0, color=INK2, lw=1)
        else:
            ax.set_ylim(0, None)
    axes[0].legend(loc="upper left", fontsize=10)
    title(fig, "Contention signals per round",
          "Dots: valid repetitions; line: mean. Retransmits rise with users and drop under the cap; "
          "ping RTT stays within ~1 ms of idle in every round.")
    fig.tight_layout()
    save(fig, "f1-per-round.png")


if __name__ == "__main__":
    R = load()
    series(R)
    per_user(R)
    per_round(R)
