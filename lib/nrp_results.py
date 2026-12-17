#!/usr/bin/env python3
"""Turn iperf3 -J outputs from NRP pods into a record in the harness results format.

One record = one round (e.g. "12 users, limited at 800M"). Each user is one iperf3 client;
the record keeps per-user metrics plus aggregate throughput and Jain's fairness index.
It is appended to results/run-<timestamp>.json, the same list-of-records layout used by
containerlab-pytest-harness/results, so both labs can be plotted and compared alike.

    python3 lib/nrp_results.py --kind f2-limited --meta limit_mbps=800 --meta site_pair=caltech-denver \\
        u01=raw/u01.json u02=raw/u02.json ... [-o results/run-X.json] [--omit-s 2]

Stability is measured as the coefficient of variation (stdev / mean) of the 1-s interval
throughput, ignoring the first --omit-s seconds (TCP slow start).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent


def summarize_user(user: str, data: dict, omit_s: float = 2.0) -> dict:
    """Metrics for one iperf3 client run (sender side JSON, as written by `iperf3 -c ... -J`)."""
    if data.get("error"):
        return {"user": user, "error": data["error"]}
    series: List[float] = []
    rtts: List[float] = []
    for iv in data.get("intervals", []):
        s = iv["sum"]
        if s.get("omitted") or s["start"] < omit_s:
            continue
        series.append(s["bits_per_second"] / 1e6)
        rtts += [st["rtt"] / 1000 for st in iv.get("streams", []) if st.get("rtt")]
    end = data.get("end", {})
    sent, recv = end.get("sum_sent", {}), end.get("sum_received", {})
    mean = statistics.mean(series) if series else 0.0
    test = data.get("start", {}).get("test_start", {})
    return {
        "user": user,
        "streams": test.get("num_streams"),
        "bytes_received": recv.get("bytes"),
        "goodput_mbps": round(recv.get("bits_per_second", 0) / 1e6, 1),   # whole test, receiver side
        "mean_mbps": round(mean, 1),                                      # after omit_s
        "cov": round(statistics.pstdev(series) / mean, 3) if mean else None,
        "min_mbps": round(min(series), 1) if series else None,
        "retransmits": sent.get("retransmits"),
        "rtt_ms_mean": round(statistics.mean(rtts), 2) if rtts else None,
        # finite transfers (iperf3 -n): time the receiver needed to get all bytes
        "completion_s": round(recv["seconds"], 2) if test.get("bytes") and "seconds" in recv else None,
        "series_mbps": [round(v, 1) for v in series],
    }


def jain(xs: List[float]) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) ** 2 / (len(xs) * sum(x * x for x in xs)), 3) if xs and any(xs) else None


def build_record(kind: str, users: Dict[str, dict], meta: Dict[str, str], omit_s: float,
                 tele: Optional[Dict[str, dict]] = None, client_cpu: Optional[float] = None,
                 server_cpu: Optional[float] = None) -> dict:
    runs = [summarize_user(u, d, omit_s) for u, d in users.items()]
    for r in runs:
        if tele and tele.get(r["user"]):
            r["telemetry"] = tele[r["user"]]
    ok = [r for r in runs if "error" not in r]
    total = round(sum(r["goodput_mbps"] for r in ok), 1)
    agg = {
        "users": len(runs),
        "failed": len(runs) - len(ok),
        "total_goodput_mbps": total,
        "jain": jain([r["goodput_mbps"] for r in ok]),
        "cov_median": round(statistics.median([r["cov"] for r in ok if r["cov"] is not None]), 3) if ok else None,
        "retransmits": sum(r["retransmits"] or 0 for r in ok),
    }
    comp = [r["completion_s"] for r in ok if r["completion_s"] is not None]
    if comp:
        agg["completion_s_max"] = max(comp)
    tl = [r["telemetry"] for r in runs if r.get("telemetry")]
    if tl:
        infl = [t["rtt_inflation_ms"] for t in tl if "rtt_inflation_ms" in t]
        if infl:
            agg["rtt_inflation_ms_median"] = round(statistics.median(infl), 2)

        per_pod: Dict[str, int] = {}
        for r in runs:
            if r.get("telemetry"):
                per_pod[r["telemetry"].get("pod")] = per_pod.get(r["telemetry"].get("pod"), 0) + (r.get("streams") or 1)

        def cpu_bound(r):  # a user whose pod was limited by CPU, not by the network
            t = r["telemetry"]
            # iperf3 runs one thread per stream: the pod's streams can use at most one core each
            threads = per_pod.get(t.get("pod"), 1)
            for side, lim in (("client", client_cpu), ("server", server_cpu)):
                if t.get(side + "_cpu", 0) >= 0.9 * min(lim or 1e9, threads):
                    return True
            return max(t.get("client_throttled_s", 0), t.get("server_throttled_s", 0)) > 0.5
        agg["cpu_bound_users"] = sum(1 for r in runs if r.get("telemetry") and cpu_bound(r))
    if tl and meta.get("rate_mbit_per_user") is not None:
        want = int(meta["rate_mbit_per_user"])
        seen = sorted({m for t in tl for m in t.get("qdisc_maxrate_mbit", [])})
        agg["qdisc_maxrate_mbit_seen"] = seen
        agg["condition_ok"] = seen == [want]   # the round ran under the cap it claims
    line = (f"{kind:<18} users={agg['users']:<4} total {total / 1000:6.2f} Gb/s  "
            f"jain {agg['jain']}  cov_med {agg['cov_median']}  retr {agg['retransmits']}"
            + (f"  completion_max {agg['completion_s_max']} s" if comp else "")
            + (f"  rtt+ {agg['rtt_inflation_ms_median']} ms" if "rtt_inflation_ms_median" in agg else "")
            + (f"  CPU-BOUND {agg['cpu_bound_users']}" if agg.get("cpu_bound_users") else "")
            + (f"  FAILED {agg['failed']}" if agg["failed"] else "")
            + ("  CONDITION-MISMATCH" if agg.get("condition_ok") is False else ""))
    return {"test": f"nrp/{kind}", "kind": kind, "line": line,
            "meta": {**meta, "omit_s": omit_s, "recorded": time.strftime("%Y-%m-%dT%H:%M:%S%z")},
            "aggregate": agg, "runs": runs}


def append(record: dict, out: Path) -> None:
    records = json.loads(out.read_text()) if out.exists() else []
    records.append(record)
    out.write_text(json.dumps(records, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("users", nargs="+", help="user=path/to/iperf3.json")
    ap.add_argument("--kind", required=True)
    ap.add_argument("--meta", action="append", default=[], metavar="KEY=VALUE", help="repeatable; kept with the record")
    ap.add_argument("--omit-s", type=float, default=2.0)
    ap.add_argument("--telemetry", type=Path, help="dir with <pod>.jsonl from collector.py")
    ap.add_argument("--pod-prefix", help="pods are <prefix>-cXX (client) and <prefix>-sXX (server)")
    ap.add_argument("--window", nargs=2, type=float, metavar=("T0", "T1"), help="round start/end, epoch s")
    ap.add_argument("--client-cpu", type=float, help="client iperf3 container CPU limit, cores")
    ap.add_argument("--server-cpu", type=float, help="server iperf3 container CPU limit, cores")
    ap.add_argument("--users-per-pod", type=int, default=1)
    ap.add_argument("-o", "--out", type=Path, default=ROOT / "results" / f"run-{time.strftime('%Y%m%d-%H%M%S')}.json")
    a = ap.parse_args()
    users = {}
    for spec in a.users:
        name, path = spec.split("=", 1)
        try:
            users[name] = json.loads(Path(path).read_text())
        except (OSError, ValueError) as e:      # kubectl exec failed, empty or truncated output
            users[name] = {"error": f"no iperf3 JSON: {e}"}
    tele = None
    if a.telemetry and a.window:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import telemetry
        tele = telemetry.summarize(a.telemetry, a.pod_prefix, list(users), *a.window, users_per_pod=a.users_per_pod)
    rec = build_record(a.kind, users, dict(m.split("=", 1) for m in a.meta), a.omit_s, tele,
                       a.client_cpu, a.server_cpu)
    append(rec, a.out)
    print(rec["line"])
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
