#!/usr/bin/env python3
"""Summarize collector.py output (telemetry/<pod>.jsonl) over one round's time window.

Several users can share a pod (fq maxrate caps each flow, so every user still has its own
edge limit). User i (1-based) uses port PORT_BASE + i - 1 and lives in pod number
ceil(i / users_per_pod): client <prefix>-cPP, server <prefix>-sPP.

Pod-level fields (shared by the users of one pod): ping_*, rtt_inflation_ms, client_cpu,
server_cpu, *_throttled_s, qdisc_drops, qdisc_maxrate_mbit (cap seen in force; 0 = none),
tx_mbps, rx_mbps.
Per-user fields (the user's own TCP flow, matched by port): tcp_retrans, app_limited_frac,
rwnd_limited_frac, sndbuf_limited_frac.

  ping_p50_ms / ping_p95_ms / ping_max_ms   active RTT probe client -> server, 10 Hz
  ping_base_ms                              median RTT in the 5 s before the round (idle path)
  rtt_inflation_ms                          ping_p95 - ping_base: queueing added by the load
  ping_loss                                 fraction of probes lost inside the window
  client_cpu / server_cpu                   iperf3 CPU use in cores (1.0 = one full core)
  client_throttled_s / server_throttled_s   time the iperf3 container was CPU-throttled
  qdisc_drops                               packets dropped by the client's tc qdisc
  tx_mbps / rx_mbps                         interface rate, client tx and server rx
  tcp_retrans                               retransmissions of the data flow (from ss)
  app_limited_frac                          share of ss samples flagged app_limited (sender-side limit)
  rwnd_limited_frac                         share of busy time limited by the receiver's window
  sndbuf_limited_frac                       share of busy time limited by the sender's socket buffer

If client_cpu or server_cpu is close to the pod's CPU limit, or throttled_s > 0, the round
was limited by CPU, not by the network. If rwnd/sndbuf fractions are high, TCP buffers were.
"""
import json
import statistics
from pathlib import Path
from typing import Dict, List, Optional


def load(path: Path) -> Dict[str, List[dict]]:
    by_type: Dict[str, List[dict]] = {}
    if not path.exists():
        return by_type
    for line in path.read_text().splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue                                     # partial last line
        by_type.setdefault(r.get("type"), []).append(r)
    return by_type


def _in(recs, t0, t1):
    return [r for r in recs if t0 <= r["t"] <= t1]


def _delta(recs, key, t0, t1) -> Optional[float]:
    """Counter growth across [t0, t1], using the last sample before/at each edge."""
    before = [r for r in recs if r["t"] <= t0 and r.get(key) is not None]
    upto = [r for r in recs if r["t"] <= t1 and r.get(key) is not None]
    if not before or not upto:
        inside = [r for r in _in(recs, t0, t1) if r.get(key) is not None]
        if len(inside) < 2:
            return None
        return inside[-1][key] - inside[0][key]
    return upto[-1][key] - before[-1][key]


def _rate(recs, key, t0, t1) -> Optional[float]:
    """Counter growth per second, from the first to the last sample inside [t0, t1].

    Dividing by the samples' own time span (not by t1 - t0) keeps the rate right when the
    1-s samples do not line up with the round's edges."""
    inside = [r for r in _in(recs, t0, t1) if r.get(key) is not None]
    if len(inside) < 2 or inside[-1]["t"] <= inside[0]["t"]:
        return None
    return (inside[-1][key] - inside[0][key]) / (inside[-1]["t"] - inside[0]["t"])


def _pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]


PORT_BASE = 5201


def pod_summary(cli: Dict[str, List[dict]], srv: Dict[str, List[dict]], t0: float, t1: float) -> dict:
    out: dict = {}
    pings = _in(cli.get("ping", []), t0, t1)
    if pings:
        rtts = [p["rtt_ms"] for p in pings]
        seqs = [p["seq"] for p in pings]
        expected = max(seqs) - min(seqs) + 1
        base = [p["rtt_ms"] for p in _in(cli.get("ping", []), t0 - 5, t0)]
        out.update(ping_p50_ms=round(_pct(rtts, .5), 2), ping_p95_ms=round(_pct(rtts, .95), 2),
                   ping_max_ms=round(max(rtts), 2), ping_loss=round(1 - len(pings) / expected, 4))
        if base:
            out["ping_base_ms"] = round(statistics.median(base), 2)
            out["rtt_inflation_ms"] = round(out["ping_p95_ms"] - out["ping_base_ms"], 2)
    for side, d in (("client", cli), ("server", srv)):
        cpu = d.get("cpu", [])
        c = _rate(cpu, "iperf_cpu_s", t0 + 1, t1)        # skip connection setup
        if c is not None:
            out[side + "_cpu"] = round(c, 2)
        th = _delta(cpu, "cg_throttled_s", t0, t1)
        if th is not None:
            out[side + "_throttled_s"] = round(th, 2)
    seen = {r.get("maxrate") for r in _in(cli.get("qdisc", []), t0, t1)}
    if seen:   # the cap actually in force during the round (None = no cap)
        out["qdisc_maxrate_mbit"] = sorted((round(m * 8 / 1e6) if m else 0) for m in seen)
    dr = _delta(cli.get("qdisc", []), "drops", t0, t1)
    if dr is not None:
        out["qdisc_drops"] = dr
    tx = _rate(cli.get("net", []), "tx_bytes", t0 + 1, t1)
    rx = _rate(srv.get("net", []), "rx_bytes", t0 + 1, t1)
    if tx is not None:
        out["tx_mbps"] = round(tx * 8 / 1e6, 1)
    if rx is not None:
        out["rx_mbps"] = round(rx * 8 / 1e6, 1)
    return out


def flow_summary(cli: Dict[str, List[dict]], port: int, t0: float, t1: float) -> dict:
    """The user's data flow: client-side flows to `port`, the one with most bytes acked.
    iperf3 opens a new data flow every round, so its counters start at zero."""
    by_flow: Dict[str, List[dict]] = {}
    for s in _in(cli.get("tcp", []), t0, t1 + 2):
        for f in s["flows"]:
            if f["peer"].rsplit(":", 1)[-1] == str(port):
                by_flow.setdefault(f["local"], []).append(f)
    if not by_flow:
        return {}
    data = max(by_flow.values(), key=lambda v: max(f.get("bytes_acked") or 0 for f in v))
    out = {"tcp_retrans": max(f.get("retrans_total") or 0 for f in data)}
    if any("app_limited" in f for f in data):
        out["app_limited_frac"] = round(sum(1 for f in data if f.get("app_limited")) / len(data), 2)
    last = max(data, key=lambda f: f.get("busy_ms") or 0)
    if last.get("busy_ms"):
        out["rwnd_limited_frac"] = round(last.get("rwnd_limited_ms", 0) / last["busy_ms"], 3)
        out["sndbuf_limited_frac"] = round(last.get("sndbuf_limited_ms", 0) / last["busy_ms"], 3)
    return out


def summarize(tdir: Path, prefix: str, users: List[str], t0: float, t1: float,
              users_per_pod: int = 1) -> Dict[str, dict]:
    """users are named u01, u02, ... in order."""
    res, pods = {}, {}
    for u in users:
        i = int(u.lstrip("u"))
        pod = "%02d" % ((i - 1) // users_per_pod + 1)
        if pod not in pods:
            cli = load(tdir / ("%s-c%s.jsonl" % (prefix, pod)))
            srv = load(tdir / ("%s-s%s.jsonl" % (prefix, pod)))
            pods[pod] = (cli, pod_summary(cli, srv, t0, t1) if (cli or srv) else {})
        cli, ps = pods[pod]
        res[u] = dict(ps, pod=pod, port=PORT_BASE + i - 1, **flow_summary(cli, PORT_BASE + i - 1, t0, t1)) if ps else {}
    return res
