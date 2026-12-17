# NRP multi-user tests for SciNet

Test plan for the SciNet / Genesis Mission agent on the
[National Research Platform (NRP / Nautilus)](https://nrp.ai), following the meetings of
15 and 16 Dec 2026: rounds with 2, 12, 100 and 1,000 represented users, per-flow rate
limits at the edge, and later path selection. Containerlab gives a controlled, known
capacity; NRP gives a real, shared WAN whose capacity is unknown.

| Phase | Goal | Status |
|---|---|---|
| 0 | Permissions, output format, conventions, own telemetry | done (2026-12-16) |
| 1 | 1, 5 and 10 users: free vs limited, own telemetry | done (2026-12-17) |
| 2 | Ramp method: find the stable operating range | — |
| 3 | 100 users: emulation cost, calibrate a flow model | — |
| 4 | 1,000 users: flow model on NRP compute, checked against a real sample | — |
| 5 | Internal bottleneck / choose destination for the next connection | — |

## Topology

![Topology: sites, and what one flow crosses](docs/topologia.png)

Clients run on the Internet2 node in Salt Lake City and servers on a Caltech node, both
NRP Kubernetes nodes. We control only the sender's edge (`tc` on the client pod's `eth0`)
and measure at both ends with our own sidecars; the node NICs and the WAN in between are
shared and not visible, which is the "partial visibility" case of the meetings.

## Results at a glance (Phase 1, 2026-12-17)

![Phase 1: topology, round design and results](docs/fase1.png)

N users share one real Internet2 path on NRP (Salt Lake City → Caltech, RTT 13 ms),
each user one TCP flow. Every scale runs two kinds of round: **free** (no cap) and
**limited** (each flow capped at the sender with `tc fq maxrate`, 5000/N Mbit/s).

| Users | Round | Total | Jain | Flow stability (CoV) | Retransmits |
|---|---|---|---|---|---|
| 1 | free / limited | 4.57 / 3.46 Gb/s | 1.00 / 1.00 | 0.090 / 0.094 | 80 / 13 |
| 5 | free / limited | 8.90 / 4.91 Gb/s | 0.95 / **1.00** | 0.205 / **0.020** | 647 / **24** |
| 10 | free / limited | 9.92 / 4.94 Gb/s | 0.98 / **1.00** | 0.253 / **0.019** | 1792 / **284** |

1. Contention starts at 5 users: free rounds fill ~9–10 Gb/s, but flows swing and
   retransmissions grow with N.
2. A per-flow cap at the edge makes the share exactly fair and each flow 10–13× steadier,
   with 6–27× fewer retransmissions, at the cost of half the total (the 5 Gb/s cap was
   arbitrary; Phase 2 looks for the highest stable cap).
3. Ping RTT stayed within ~1 ms of idle in every round: retransmissions, not delay, showed
   contention.
4. One flow alone reaches only 3.9–5.1 Gb/s on a path that carries ~10; CPU, receiver
   window and socket buffer were ruled out. Still open.

Details, per-user charts and excluded runs: [Phase 1](#phase-1-1-5-and-10-users).

### What the meetings proposed and what was tested

| Proposed (meetings of 15–16 Dec) | Done here | Status |
|---|---|---|
| Per-flow rate limits at the edge with Linux `tc` | Phase 0: allowed on NRP. Phase 1: applied per user and measured | tested |
| Rounds of 2, 12, 100 and 1,000 users | 1, 5 and 10 users on a real WAN (not Containerlab) | small scales only; 100 and 1,000 in Phases 3–4 |
| L2 overlay with a defined capacity | Not here: NRP capacity is unknown and shared | the opposite case; defined capacity belongs to Containerlab |
| Rates from a known residual capacity | A fixed 5 Gb/s total split equally | approximated; the total was chosen, not measured |
| Rates from a ramp under partial visibility | Not yet. Phase 1 shows which signal to watch: retransmissions | Phase 2 |
| Internal bottlenecks (PolKA) | Telemetry sees only the edges; the single-flow ceiling is a first case | Phase 5 |
| CMS use case: which replica serves the next connection | One destination only | spread destinations, below |
| Agent path selection, digital twin | Phase 1 data can calibrate a flow model | Phases 3–5 |

### Metrics

| Metric | Meaning |
|---|---|
| Total | Sum of users' goodput (bytes received / duration) |
| Jain | Jain's fairness index (Σx)² / (n·Σx²) over users' goodput: 1 = equal shares, 1/n = one user takes all. It is lenient: two users at 2 and 1 Gb/s still score 0.90 |
| CoV | Coefficient of variation of a user's 1-s throughput (first 2 s left out), median over users: lower = steadier flow |
| Retransmits | TCP retransmissions in the round, all users (iperf3, cross-checked with `ss`) |
| RTT inflation | Median ping RTT during the round minus the idle RTT just before it |
| `condition_ok` | The cap seen in the qdisc telemetry equals the cap the round asked for |
| `CPU-BOUND` | A pod's iperf3 used ≥ 90% of its CPU ceiling or was throttled > 0.5 s |

## Phase 0

![Phase 0: permission probe, own telemetry, output format](docs/fase0.png)

### 1. What NRP allows for rate control — done (2026-12-16)

`fase0/probe.sh` starts a pod asking for `NET_ADMIN` and tries `tc` inside it.
Result ([`results/fase0-probe-20261216-213144.txt`](results/fase0-probe-20261216-213144.txt)):

| Check | Result |
|---|---|
| `NET_ADMIN` capability | **accepted** by admission in `experiment-01` |
| `tc qdisc ... fq maxrate 500mbit` on `eth0` | works |
| `tc qdisc ... tbf rate 500mbit` on `eth0` | works |
| iperf3 in `nicolaka/netshoot` | 3.20, has `-b` and `--fq-rate` |

So per-flow limits can be applied at the pod edge with `tc` (what the agent would do),
and `iperf3 --fq-rate` stays as a fallback that needs no privilege. Limits on `eth0`
shape egress only: to limit a user, shape at the sender.

### 2. Tell the NRP admins — postponed

Decision (2026-12-17): run 1, 5 and 10 users within normal namespace use first; ask NRP
for more resources once there is a topology model and first results.

### 3. One output format — done

`lib/nrp_results.py` turns `iperf3 -J` outputs into one record per round, appended to
`results/run-<timestamp>.json` in the same list-of-records layout as
`containerlab-pytest-harness/results`.

```sh
python3 lib/nrp_results.py --kind f2-limited --meta limit_mbps=800 --meta pair=caltech-denver \
    u01=raw/u01.json u02=raw/u02.json
```

Per user: goodput, mean and minimum 1-s throughput, coefficient of variation (stability),
retransmits, mean RTT, completion time for finite transfers (`iperf3 -n`).
Per round: total goodput, Jain's fairness index, median CoV, failed users.
The first 2 s (slow start) are left out of the stability numbers (`--omit-s`).

### 4. Users, flows and pods — convention

- **user** = one iperf3 client process with its own port and its own rate limit;
  1 TCP stream unless the round says otherwise (`-P k` = one user with k flows).
- **up to 10 users:** up to 5 users per client/server pod pair (1 CPU each). `fq maxrate`
  caps each flow, so users sharing a pod still get their own edge limit. One pod per user
  was the first plan, but nodes rarely had free CPU for 10–20 pods.
- **100 users:** more users per pod (e.g. 10 pods × 10), same per-flow cap.
- **1,000 users:** flow model, not real flows; a real sample of ~100 to check it.
- Every round is repeated and free/limited rounds are interleaved, with the order flipped
  each repetition, because third-party traffic changes over time.

### 5. Still open

- Primary metric for Gate 1 (candidate: transfer completion time).
- Which Internet2 nodes have free CPU for spread-destination rounds (Denver could not fit
  1.25 CPU on 2026-12-17).

## Phase 1: 1, 5 and 10 users

`fase1/rounds.sh` gives every user its own iperf3 port and puts `USERS_PER_POD` users
(default 5) in one client/server pod pair, each pod with its own CPU and a telemetry
sidecar. Sharing a pod keeps per-user edge limits because `fq maxrate` caps *each flow*.
For each scale and repetition it runs two interleaved rounds that differ only in the cap:

| Round | Client qdisc (deleted and re-added every round, then read back) |
|---|---|
| `free` | `tc qdisc add dev eth0 root fq` |
| `limited` | `tc qdisc add dev eth0 root fq maxrate <LIMIT_TOTAL/N>mbit` |

All clients start together on the pod clock. After each scale the telemetry of every pod
is fetched and one record per round goes to `results/run-<RUNID>.json`.

```sh
NS=experiment-01 IPERF_OPTS=-Z ./fase1/rounds.sh                       # 1, 5, 10 users, 3 reps, 30 s
SCALES="1" REPS=1 DUR=10 PAUSE=5 ./fase1/rounds.sh                     # quick test (~2 min)
CLIENT_NODES=a,b SERVER_NODES=c,d ./fase1/rounds.sh                    # spread users over nodes
```

Knobs: `SCALES`, `REPS`, `DUR`, `PAUSE`, `LIMIT_TOTAL` (Mbit/s split among users),
`USERS_PER_POD`, `CLIENT_CPU`, `SERVER_CPU`, `IPERF_OPTS` (e.g. `-Z`), `INTERVAL` (collector period), `WAIT_S`.

### Own telemetry: `lib/collector.py`

A sidecar in every pod (same network namespace; `shareProcessNamespace` lets it see
iperf3). Python standard library only, loaded from a ConfigMap, writes JSONL:

| Signal | Source | Tells |
|---|---|---|
| cwnd, RTT, retransmits, delivery/pacing rate, `app_limited` | `ss -ti` | contention as each flow sees it; sender-side limits |
| interface bytes/packets/drops | `/proc/net/dev` | real rate, independent of iperf3 |
| qdisc drops, backlog, throttled | `tc -s -j qdisc` | whether the edge limit is acting |
| RTT probe at 10 Hz to the peer | `ping -D` | queueing on the path: RTT rises before loss |
| iperf3 CPU and cgroup throttling | `/proc/<pid>/stat`, cgroup `cpu.stat` | rule out CPU as the bottleneck |

`lib/telemetry.py` cuts each round's window and adds per user: RTT p50/p95 and inflation
over the idle path, probe loss, client/server CPU, qdisc drops, interface rates, TCP
retransmits. A round is flagged `CPU-BOUND` when iperf3 uses ≥ 90% of a core per stream.
This is edge-only visibility: shared bottlenecks inside NRP/Internet2 are inferred from
RTT and loss moving together across flows, the "partial visibility" case from the meetings.

Setup: client pods on `pas.salt.net.internet2.edu` (Internet2, Salt Lake City), server pods
on `k8s-gen4-07.ultralight.org` (Caltech), image `nicolaka/netshoot` (iperf3 3.20),
namespace `experiment-01`, `iperf3 -Z` (zerocopy, so one flow is not CPU-bound).

### Results (2026-12-17, Salt Lake → Caltech, RTT 13 ms, `-Z`, 3 reps × 30 s)

[`results/run-f1-1217c.json`](results/run-f1-1217c.json) (1 and 5 users),
[`results/run-f1-1217e.json`](results/run-f1-1217e.json) (10 users).
Limited = `fq maxrate` of 5000/N Mbit/s per user. Mean (min–max) over valid rounds;
every round's cap was checked against telemetry, no round was CPU-throttled.

| Scale / round | Valid | Total Gb/s | Jain | Median CoV | Retransmits | Per user, Mb/s |
|---|---|---|---|---|---|---|
| 1 free | 3/3 | 4.57 (3.94–5.12) | 1.00 | 0.090 (0.069–0.110) | 80 (47–109) | 3942–5118 |
| 1 limited 5000 | 3/3 | 3.46 (3.29–3.61) | 1.00 | 0.094 (0.064–0.127) | 13 (7–19) | 3290–3606 |
| 5 free | 3/3 | 8.90 (8.49–9.12) | 0.95 (0.92–0.97) | 0.205 (0.170–0.251) | 647 (382–894) | 1186–2661 |
| 5 limited 1000 | 2/3 | 4.91 (4.88–4.93) | 1.00 | 0.020 | 24 (1–47) | 976–987 |
| 10 free | 3/3 | 9.92 (9.41–10.47) | 0.98 (0.97–0.98) | 0.253 (0.241–0.266) | 1792 (1341–2019) | 700–1302 |
| 10 limited 500 | 3/3 | 4.94 (4.93–4.94) | 1.00 | 0.019 (0.017–0.022) | 284 (277–296) | 491–495 |

Charts (`python3 docs/results_plots.py`, valid rounds only):

![Each user's 1-s throughput, free vs limited](docs/resultados/f1-series.png)

![Goodput per user, every repetition](docs/resultados/f1-per-user.png)

![Total, retransmits and RTT per round](docs/resultados/f1-per-round.png)

What it shows:

- **Contention appears from 5 users on.** Free rounds reach ~9–10 Gb/s in total, but each
  flow oscillates (CoV 0.2–0.25) and retransmissions grow with N (~650 at 5, ~1,800 at 10).
- **A per-flow cap at the edge trades total throughput for stability.** At 5 and 10 users
  the limited rounds are perfectly fair (Jain 1.00), 10–13× steadier and have 6–27× fewer
  retransmissions, but carry half the total. 5 Gb/s was an arbitrary cap: the ramp method
  (Phase 2) should find the highest cap that stays stable, probably between 5 and 9 Gb/s.
- **The path has capacity one flow does not use.** One flow gets 3.9–5.1 Gb/s; ten get ~10.
  No CPU, receiver-window or socket-buffer limit was seen for the single flow
  (`rwnd_limited` < 1%), so its ceiling is still unexplained (TCP dynamics on a shared path?).
- **`fq maxrate` accuracy depends on the rate:** 98–99% of the cap at 500 and 1000 Mbit/s,
  but a 5000 Mbit/s cap held a single flow at ~3.5 Gb/s, below the free rate. High caps
  on one flow need calibration before an agent uses them.
- **RTT did not inflate** (p95 within ~1 ms of idle): the queue that causes the
  retransmissions is not visible to a 10 Hz ping. Loss/retransmit counters were the clear
  contention signal; RTT was not.

Runs excluded, kept for the record:

| File | Problem |
|---|---|
| `run-f1-1217a.INVALID-*`, `run-f1-1217b.INVALID-*` | `tc qdisc replace … fq` keeps the previous `maxrate`, so "free" rounds after a limited one were capped. Fixed: `del` + `add`, read back before each round, telemetry check per record (`condition_ok`). |
| `run-f1-1217d.CPU-THROTTLED-*` | Client pods at 0.5 CPU were CFS-throttled 3–7 s per round in free rounds (bursty, though mean use was 0.2). Client back to 1 CPU. |
| 5 limited rep 1 (in `run-f1-1217c`) | `kubectl exec` dropped the output of 3 users (telemetry shows they transferred normally). Fixed: iperf3 writes `--logfile` in the pod, fetched with retries. |

Scheduling: free CPU moves during the day. `pas.denv` (Denver) and `fiona.nwsc.ucar.edu`
could not fit 1.25 CPU this morning; `k8s-gen4-07` (Caltech) held 1 server pod at 1.75 CPU
but not 2. Current sizes: client 1 CPU, server 1 CPU, sidecar 0.25, 5 users per pod.

### Next steps

- **Phase 2, ramp:** raise the per-flow cap step by step under 5 and 10 users and stop when
  retransmissions jump; that gives the highest stable cap (expected between 5 and 9 Gb/s total).
- **Single-flow ceiling:** test other congestion control (BBR vs CUBIC), larger socket
  buffers and the reverse direction, to explain why one flow stops at 4–5 Gb/s.
- **Calibrate `fq maxrate` at high rates** before an agent uses caps above ~1 Gb/s per flow.
- **More repetitions** (≥ 5) and other times of day, since third-party traffic moves.

## Later: spread destinations (option B, to think through)

Instead of N users on one path, clients on several Internet2 nodes (Salt Lake, Boise,
Phoenix, Missoula, …) sending to one site: different paths that only share the last
segments near the destination, like CMS sites feeding one storage. It is also the setting
where an agent chooses *which replica/destination* the next connection uses (meeting of
15 Dec: "select another IP for the next connection"). Not run yet.

## Files

| File | What it does |
|---|---|
| `fase0/probe-caps.yaml`, `fase0/probe.sh` | Permission / `tc` / iperf3 probe, self-deletes in 5 min |
| `lib/nrp_results.py` | iperf3 JSON (+ telemetry) → harness-style results record |
| `lib/collector.py` | Telemetry sidecar |
| `lib/telemetry.py` | Per-round telemetry summary |
| `docs/results_plots.py` | Phase 1 result charts in `docs/resultados/` |
| `docs/figures.py` | Draws `docs/fase0`, `docs/fase1` and `docs/topologia` (SVG + PNG) |
| `fase1/rounds.sh` | 1/5/10-user rounds, free vs limited |
| `raw/<RUNID>/` | Written by `rounds.sh`: iperf3 JSON per user/round, telemetry JSONL per pod, log (not in git; `results/*.json` hold every round's summary and per-second series) |
| `results/` | Raw probe output and `run-*.json` records |

## Reproduce

Needs `kubectl` with the NRP context (`nautilus`) and a namespace you can use, Python 3,
`matplotlib` for the charts and `rsvg-convert` for the PNG figures.

```sh
./fase0/probe.sh                                  # can pods use NET_ADMIN and tc?
NS=experiment-01 IPERF_OPTS=-Z ./fase1/rounds.sh  # Phase 1 (~25 min for 1, 5 and 10 users)
python3 docs/results_plots.py                     # charts in docs/resultados/
python3 docs/figures.py                           # docs/fase0, fase1, topologia
```

Pods delete themselves (`activeDeadlineSeconds`) and the script removes them on exit.

NRP gotchas (namespace metadata, `nodeName` blocked, tainted nodes, idle pods) are in
[nrp-caltech-denver-nettest](https://github.com/eversonscherrer/nrp-caltech-denver-nettest).
