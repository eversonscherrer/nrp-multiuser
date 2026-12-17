#!/usr/bin/env python3
"""SciNet telemetry sidecar: samples what an endpoint can see of the network, from inside the pod.

Runs as a second container in the same pod as iperf3 (same network namespace, and with
shareProcessNamespace: true it can also see the iperf3 process). Writes one JSON object per
line to $OUT (default /data/telemetry.jsonl):

  {"type":"net",   "t":..., "rx_bytes":..., "tx_bytes":..., "rx_packets":..., "tx_packets":..., "rx_drop":..., "tx_drop":...}
  {"type":"tcp",   "t":..., "flows":[{"local":..., "peer":..., "cwnd":..., "rtt_ms":..., "rttvar_ms":...,
                                       "retrans_total":..., "delivery_mbps":..., "pacing_mbps":..., "bytes_acked":..., "app_limited":...,
                                       "busy_ms":..., "rwnd_limited_ms":..., "sndbuf_limited_ms":...}]}
  {"type":"qdisc", "t":..., "kind":"fq", "bytes":..., "drops":..., "overlimits":..., "backlog":..., "throttled":...}
  {"type":"cpu",   "t":..., "iperf_cpu_s":..., "cg_usage_s":..., "cg_throttled_s":..., "cg_nr_throttled":...}
  {"type":"ping",  "t":..., "seq":..., "rtt_ms":...}                  (only when $PEER is set; 10 Hz)

Counters are cumulative: rates and deltas are computed offline (lib/telemetry.py).
Environment: INTERVAL (s, default 1.0), PEER (IP to ping), PING_INTERVAL (s, default 0.1),
IFACE (default eth0), PORT_MIN/PORT_MAX (iperf3 ports, default 5201-5299), OUT.
Standard library only; it must also run on Python 3.9.
"""
import json
import os
import re
import subprocess
import threading
import time

INTERVAL = float(os.environ.get("INTERVAL", "1.0"))
PEER = os.environ.get("PEER", "")
PING_INTERVAL = os.environ.get("PING_INTERVAL", "0.1")
IFACE = os.environ.get("IFACE", "eth0")
PORT_MIN = int(os.environ.get("PORT_MIN", "5201"))   # iperf3 ports: one per user
PORT_MAX = int(os.environ.get("PORT_MAX", "5299"))
OUT = os.environ.get("OUT", "/data/telemetry.jsonl")
TICK = os.sysconf("SC_CLK_TCK")

_lock = threading.Lock()
_out = open(OUT, "a", buffering=1)


def emit(rec):
    with _lock:
        _out.write(json.dumps(rec, separators=(",", ":")) + "\n")


def run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return ""


# ---------- interface counters ----------
def net_sample():
    with open("/proc/net/dev") as f:
        for line in f:
            if line.strip().startswith(IFACE + ":"):
                v = line.split(":", 1)[1].split()
                return {"rx_bytes": int(v[0]), "rx_packets": int(v[1]), "rx_drop": int(v[3]),
                        "tx_bytes": int(v[8]), "tx_packets": int(v[9]), "tx_drop": int(v[11])}
    return None


# ---------- TCP state of the iperf3 flows ----------
_num = r"([\d.]+)"
_RE = {
    "cwnd": re.compile(r"\bcwnd:(\d+)"),
    "rtt": re.compile(r"\brtt:" + _num + "/" + _num),
    "retrans": re.compile(r"\bretrans:\d+/(\d+)"),
    "delivery": re.compile(r"\bdelivery_rate (\d+(?:\.\d+)?)([KMG]?)bps"),
    "pacing": re.compile(r"\bpacing_rate (\d+(?:\.\d+)?)([KMG]?)bps"),
    "acked": re.compile(r"\bbytes_acked:(\d+)"),
    "busy": re.compile(r"\bbusy:(\d+)ms"),                     # time with data in flight
    "rwnd": re.compile(r"\brwnd_limited:(\d+)ms"),             # ...limited by the receiver's window
    "sndbuf": re.compile(r"\bsndbuf_limited:(\d+)ms"),         # ...limited by the sender's socket buffer
}
_MULT = {"": 1e-6, "K": 1e-3, "M": 1.0, "G": 1e3}


def _rate(m):
    return round(float(m.group(1)) * _MULT[m.group(2)], 2) if m else None


def tcp_sample():
    txt = run("ss", "-tinH", "state", "established")
    flows, cur = [], None
    for line in txt.splitlines():
        if not line.startswith((" ", "\t")):           # socket line: Recv-Q Send-Q Local Peer
            parts = line.split()
            cur = None
            if len(parts) >= 4:
                ports = {int(x.rsplit(":", 1)[1]) for x in parts[2:4] if x.rsplit(":", 1)[-1].isdigit()}
                if any(PORT_MIN <= p <= PORT_MAX for p in ports):
                    cur = {"local": parts[2], "peer": parts[3]}
            continue
        if cur is None:
            continue
        g = {k: r.search(line) for k, r in _RE.items()}
        cur.update({                                    # includes iperf3's small control connection

            "cwnd": int(g["cwnd"].group(1)) if g["cwnd"] else None,
            "rtt_ms": float(g["rtt"].group(1)) if g["rtt"] else None,
            "rttvar_ms": float(g["rtt"].group(2)) if g["rtt"] else None,
            "retrans_total": int(g["retrans"].group(1)) if g["retrans"] else 0,
            "delivery_mbps": _rate(g["delivery"]),
            "pacing_mbps": _rate(g["pacing"]),
            "bytes_acked": int(g["acked"].group(1)) if g["acked"] else None,
            "app_limited": bool(re.search(r"\bapp_limited\b", line)),
            "busy_ms": int(g["busy"].group(1)) if g["busy"] else None,
            "rwnd_limited_ms": int(g["rwnd"].group(1)) if g["rwnd"] else 0,
            "sndbuf_limited_ms": int(g["sndbuf"].group(1)) if g["sndbuf"] else 0,
        })
        flows.append(cur)
        cur = None
    return flows


# ---------- rate limiter on the interface ----------
def qdisc_sample():
    try:
        q = json.loads(run("tc", "-s", "-j", "qdisc", "show", "dev", IFACE) or "[]")
    except ValueError:
        return None
    root = next((x for x in q if x.get("root")), q[0] if q else None)
    if not root:
        return None
    return {"kind": root.get("kind"), "bytes": root.get("bytes"), "drops": root.get("drops"),
            "overlimits": root.get("overlimits"), "backlog": root.get("backlog"),
            "throttled": root.get("throttled"), "maxrate": (root.get("options") or {}).get("maxrate")}


# ---------- CPU of the iperf3 container ----------
def _iperf_pids():
    pids = []
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                with open("/proc/%s/comm" % p) as f:
                    if f.read().strip() == "iperf3":
                        pids.append(p)
            except OSError:
                pass
    return pids


def cpu_sample():
    rec, total, cg = {}, 0, None
    for p in _iperf_pids():
        try:
            with open("/proc/%s/stat" % p) as f:
                v = f.read().rsplit(")", 1)[1].split()
            total += int(v[11]) + int(v[12])            # utime + stime (ticks)
            cg = cg or p
        except OSError:
            pass
    rec["iperf_cpu_s"] = round(total / TICK, 3)
    if cg:                                               # the iperf3 container's own cgroup (v2)
        try:
            with open("/proc/%s/root/sys/fs/cgroup/cpu.stat" % cg) as f:
                st = dict(l.split() for l in f if l.strip())
            rec.update(cg_usage_s=int(st["usage_usec"]) / 1e6, cg_throttled_s=int(st["throttled_usec"]) / 1e6,
                       cg_nr_throttled=int(st["nr_throttled"]))
        except (OSError, KeyError, ValueError):
            pass
    return rec


# ---------- active RTT probe ----------
def ping_loop():
    rx = re.compile(r"^\[(\d+\.\d+)\].*icmp_seq=(\d+).*time=([\d.]+) ms")
    while True:
        p = subprocess.Popen(["ping", "-D", "-n", "-i", PING_INTERVAL, PEER],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        for line in p.stdout:
            m = rx.match(line)
            if m:
                emit({"type": "ping", "t": float(m.group(1)), "seq": int(m.group(2)), "rtt_ms": float(m.group(3))})
        time.sleep(1)                                    # ping exited (peer gone?): retry


def main():
    emit({"type": "start", "t": time.time(), "interval": INTERVAL, "peer": PEER, "iface": IFACE,
          "pod": os.environ.get("HOSTNAME"), "node": os.environ.get("NODE_NAME")})
    if PEER:
        threading.Thread(target=ping_loop, daemon=True).start()
    nxt = time.time()
    while True:
        t = time.time()
        for typ, fn in (("net", net_sample), ("qdisc", qdisc_sample), ("cpu", cpu_sample)):
            try:
                r = fn()
                if r:
                    emit(dict(type=typ, t=round(t, 3), **r))
            except Exception as e:                       # a missing tool must not kill the sidecar
                emit({"type": "error", "t": t, "src": typ, "msg": str(e)})
        try:
            fl = tcp_sample()
            if fl:
                emit({"type": "tcp", "t": round(t, 3), "flows": fl})
        except Exception as e:
            emit({"type": "error", "t": t, "src": "tcp", "msg": str(e)})
        nxt += INTERVAL
        time.sleep(max(0.0, nxt - time.time()))


if __name__ == "__main__":
    main()
