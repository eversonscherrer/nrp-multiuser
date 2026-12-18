# NRP multi-user tests for SciNet

Several users share one real network path on the
[National Research Platform (NRP / Nautilus)](https://nrp.ai). We compare letting their
TCP flows compete freely with capping each flow at the sender's edge using Linux `tc`,
the control the SciNet agent would use. Everything is measured with our own telemetry.

| Phase | Goal | Status |
|---|---|---|
| 0 | Can pods use `tc` on NRP? Own telemetry and results format | done |
| 1 | 1, 5 and 10 users: free vs capped | done |
| 2 | Ramp: find the highest cap that stays stable | next |
| 3–4 | 100 and 1,000 users (flow model) | planned |
| 5 | Internal bottlenecks, choosing the destination | planned |

## Topology

```mermaid
flowchart LR
  subgraph SLC["Salt Lake City (Internet2 node)"]
    C1["Client pod 1<br/>users 1-5"]
    C2["Client pod 2<br/>users 6-10"]
  end
  NET(["Internet2<br/>RTT 13 ms<br/>shared, capacity unknown"])
  subgraph CIT["Caltech (NRP node)"]
    S1["Server pod 1<br/>users 1-5"]
    S2["Server pod 2<br/>users 6-10"]
  end
  C1 -- "tc cap per flow" --> NET
  C2 -- "tc cap per flow" --> NET
  NET --> S1
  NET --> S2
```

Each user is one iperf3 flow. Every pod also runs a telemetry sidecar. Pod 2 on each
side runs only in the 10-user rounds.

Clients run on the Internet2 node in Salt Lake City, servers on a Caltech node
(RTT 13 ms). We control only the sender's edge and measure at both ends; the network
in between is shared with other traffic and not visible to us.

## Phase 0 — setup

![Phase 0](docs/fase0.png)

- NRP accepts `NET_ADMIN` in pods, so `tc qdisc fq maxrate` can cap each TCP flow.
- A sidecar in every pod records TCP state, interface bytes, qdisc, ping and CPU
  (`lib/collector.py`).
- Each round becomes one JSON record (`lib/nrp_results.py`), in the same format as
  containerlab-pytest-harness.

## Phase 1 — 1, 5 and 10 users

![Phase 1](docs/fase1.png)

Each user is one TCP flow. Every repetition has two rounds: **free** (no cap) and
**capped** (5000/N Mbit/s per user). 3 repetitions × 30 s, `iperf3 -Z`, 2026-12-17.

| Users | Total (free / capped) | Jain | Stability, CoV | Retransmits |
|---|---|---|---|---|
| 1 | 4.57 / 3.46 Gb/s | 1.00 / 1.00 | 0.090 / 0.094 | 80 / 13 |
| 5 | 8.90 / 4.91 Gb/s | 0.95 / 1.00 | 0.205 / 0.020 | 647 / 24 |
| 10 | 9.92 / 4.94 Gb/s | 0.98 / 1.00 | 0.253 / 0.019 | 1792 / 284 |

**Findings**

1. **Contention starts at 5 users.** Free flows fill ~10 Gb/s together but swing a lot,
   and retransmissions grow with the number of users.
2. **The cap makes sharing fair and steady:** Jain 1.00, flows 10–13× steadier and 6–27×
   fewer retransmissions, but at half the total. The 5 Gb/s cap was arbitrary; Phase 2
   looks for the best one.
3. **RTT did not rise** (within ~1 ms of idle). Retransmissions, not delay, showed contention.
4. **One flow alone stops at 4–5 Gb/s** on a path that carries ~10. Not CPU or TCP window;
   still open.

**Charts**

![Throughput per second](docs/resultados/f1-series.png)
![Throughput per user](docs/resultados/f1-per-user.png)
![Signals per round](docs/resultados/f1-per-round.png)

## Meeting proposals vs what was tested

| Proposal | Status |
|---|---|
| Per-flow rate limits at the edge with `tc` | tested (Phases 0–1) |
| Rounds of 2, 12, 100, 1,000 users | 1, 5 and 10 done; 100 and 1,000 in Phases 3–4 |
| Rate from a known residual capacity | approximated with a fixed 5 Gb/s total |
| Rate from a ramp under partial visibility | Phase 2; signal to watch: retransmissions |
| L2 overlay with defined capacity | not on NRP (capacity unknown); Containerlab |
| Internal bottlenecks, CMS replica choice | Phase 5 / spread destinations |

## Metrics

- **Jain** — fairness, (Σx)² / (n·Σx²): 1 = equal shares. Lenient: 2 and 1 Gb/s still give 0.90.
- **CoV** — how much a flow's per-second rate varies (lower = steadier).
- **Retransmits** — TCP segments sent again, all users in the round.

## Excluded runs

Kept in `results/` with the problem in the file name. Each one led to a fix in `rounds.sh`:

- `*.INVALID-free-rounds-capped` — `tc qdisc replace` kept the old cap in free rounds.
  Now the qdisc is deleted, re-added and checked before every round.
- `*.CPU-THROTTLED-free-rounds` — client pods with 0.5 CPU were throttled. Now 1 CPU.
- `run-smoke*` — short test runs.

## Next steps

- **Phase 2:** raise the cap step by step until retransmissions jump.
- Find why a single flow stops at 4–5 Gb/s (BBR vs CUBIC, buffers).
- **Spread destinations:** clients on several Internet2 nodes sending to one site.

## Run it

Needs `kubectl` with the NRP context and a namespace, Python 3, `matplotlib`, `rsvg-convert`.

```sh
./fase0/probe.sh                                  # check NET_ADMIN and tc
NS=experiment-01 IPERF_OPTS=-Z ./fase1/rounds.sh  # Phase 1, ~25 min
python3 docs/results_plots.py                     # charts
python3 docs/figures.py                           # figures
```

| Path | Content |
|---|---|
| `fase0/` | Permission probe |
| `fase1/rounds.sh` | Runs the rounds, collects telemetry, writes results |
| `lib/` | Telemetry sidecar and result processing |
| `results/` | One JSON record per round |
| `docs/` | Figures and charts, with the scripts that draw them |
