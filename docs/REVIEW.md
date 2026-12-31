# Codebase Review & Recommendations — `trystero-relay`

## Outcome (2026-12-29)

Implemented, except these, which did not hold up when tried:

- **`dbParams.mapsize` (3.1)**: strfry aborts at its next cleanup with a full map just as it does with a full disk. There
  is no `SIGBUS` either way. Shorter retention and a lower sustained limit per visitor keep it from filling instead. See
  [Nothing on disk](DESIGN.md#nothing-on-disk).
- **`maxEventSize = 16384` (3.2)**: limits each message, not the total, and a refused handshake makes Trystero leave.
- **`normalize-uri` (4.2)**: experimental in HAProxy 3.2, and there is nothing to fix: `//metrics` returns strfry's
  landing page, not its totals.

The text below is the review as written; its line numbers refer to the code before these changes.

## Executive Summary

`trystero-relay` is an unusually disciplined, cohesive, and well-documented project. In roughly 900 lines of application, configuration, script, and test code, it delivers a hardened, zero-disk-state Nostr ephemeral signaling relay for WebRTC introductions, protected by per-visitor bandwidth shaping and paired with a lightweight `/proc` + SQLite telemetry page and real-WebRTC end-to-end self-tests across Trystero `0.26` and `0.27`.

```mermaid
flowchart LR
    Internet["Visitors / Cloudflare Tunnel"] --> Gate["gate (HAProxy 3.2)<br/>200 conn & 300 KB/s per IP"]
    Gate -->|"WebSocket & NIP-11"| Strfry["relay: strfry 1.1.4<br/>tmpfs /data (256 MB)"]
    Gate -->|"/stats/* (maxconn 4)"| StatsHTTP["relay: relay_stats.py (:7778)<br/>SQLite /stats/stats.db"]
    Strfry <-->|"JSONL stdin/stdout"| Policy["ephemeral_only.py<br/>kinds 20000-29999 only"]
    StatsHTTP -->|"1/min scrape /metrics & /proc"| Strfry
```

### What Stands Out Positively

- **Clear architectural seams & documented trade-offs**: [`docs/DESIGN.md`](DESIGN.md) records not just *what* was built, but *what was rejected and why* (e.g., throttling in HAProxy before signature verification rather than inside the write policy; keeping `/data` on `tmpfs`).
- **Container & runtime hardening**: `cap_drop: [ALL]`, `no-new-privileges:true`, `read_only: true`, non-root UID `10001`, `pids_limit`, explicit CPU/memory caps and `cpu_shares: 256`, `tini` for signal forwarding, and a SHA-256 digest pin on the base image in [`Dockerfile`](../Dockerfile#L2).
- **High-signal verification**: Strict static checks (`ruff` `ALL`, `mypy --strict`, `vulture`, `shellcheck --severity=style`, `tsc --strict` with `checkJs`, `typescript-eslint` `strictTypeChecked`, `knip`) and real headless WebRTC peer handshakes via `werift` on both x86\_64 and native ARM64 runners in [`.github/workflows/ci.yml`](../.github/workflows/ci.yml#L5-L8).

---

## Summary of Recommendations

| Priority | Area | Finding | Effort |
| :--- | :--- | :--- | :--- |
| **P1 — Bug** | Stats UI & SQL | Client-side window totals (`Handshake messages`, `Refused`) can misreport by >30× on bucketed views; `"now"` tiles serve stale data after downtime | Small |
| **P1 — Bug** | Process telemetry | `#!/usr/bin/env python3` resets `/proc/<pid>/stat` `comm` to `python3`, silently excluding `ephemeral_only.py` CPU & RSS | Trivial |
| **P2 — Resilience** | LMDB / DoS | Two visitors at the `300 KB/s` cap can exceed the `256m` `/data` `tmpfs` within the `600s` expiry window and `SIGBUS`-crash `strfry` | Small |
| **P2 — Security** | Proxy trust | Non-Cloudflare proxies (e.g., Caddy) allow `CF-Connecting-IP` header spoofing if unedited, bypassing rate & connection limits | Small |
| **P2 — Bug** | Stats collector | Uncaught `OSError` on initial `measure()` causes cold-start crashes; post-outage counter resets divide by stale `elapsed` | Small |
| **P3 — Privacy & UI** | `/stats/` page | Third-party `jsdelivr` CDN leaks relay hostname/IP, breaks offline `stats.sh` tunnels, and fails silently if blocked; missing CSP/WAL | Small |
| **P3 — Ops & DX** | Compose, scripts, E2E | Missing `ulimits.nofile`, unpinned `cloudflared:latest`, loopback healthcheck socket counting, `deploy.sh` quoting/`rsync`, `check.sh` bootstrap, E2E child-crash hang | Small |

---

## Detailed Findings & Recommendations

### 1. Accurate Window Totals and Freshness Checks on `/stats/` (P1)

**Files:** [`stats/page.js`](../stats/page.js#L91-L112), [`stats/relay_stats.py`](../stats/relay_stats.py#L53-L56), [`stats/relay_stats.py`](../stats/relay_stats.py#L156-L163)

`tiles()` in [`stats/page.js`](../stats/page.js#L91-L112) estimates `"Handshake messages"` and `"Refused"` over the selected window by multiplying the unweighted mean of bucket averages by an estimated `minutesCovered(rows, hours)`:

```js
const total = (measure) =>
  whole((d3.mean(rows, (row) => row[measure]) ?? 0) * minutesCovered(rows, hours));
```

Because `HISTORY` in [`stats/relay_stats.py`](../stats/relay_stats.py#L53-L55) pre-aggregates 1-minute samples into buckets of up to **270 minutes** (on the 90-day view), this creates three concrete inaccuracies:

1. **Sparse/boundary bucket inflation (up to 36× overcount)**: Partially populated buckets (a young relay, the current trailing bucket, or buckets straddling a restart) receive the same weight in `d3.mean` and `rows.length * step` as full 270-minute buckets. For example, 15 minutes of traffic at 5 msgs/min (75 actual messages) straddling a 4.5-hour bucket boundary produces `rows.length === 2` and `step = 16,200s`, reporting **2,700 messages** instead of 75.
2. **Single-bucket fallback undercount**: When all samples fall into a single bucket (`rows.length === 1`), `d3.pairs(rows)` is empty and `step` falls back to `MINUTES_PER_HOUR` (`60` seconds — a unit-mismatched constant reuse, since `step` is in seconds), counting the entire bucket as 1 minute (reporting **5 messages** instead of 75).
3. **Stale `"now"` tiles**: `LATEST` (`SELECT * FROM samples ORDER BY at DESC LIMIT 1`) has no `WHERE at >= :since` clause. If collection stopped >24 hours ago, `latest[0]` is days old while `merged` is empty — `"Connected now"`, `"CPU now"`, and `"Memory now"` display multi-day-old readings as `"now"` while `"Most at once"` displays `0`.

> [!TIP]
> Let SQLite compute exact window sums (`SELECT COALESCE(SUM(events), 0), COALESCE(SUM(refused), 0) FROM samples WHERE at >= :since`) inside `history(hours)` in [`stats/relay_stats.py`](../stats/relay_stats.py#L156-L163) and return `totals` alongside `latest` and `merged`. This removes `minutesCovered()` entirely and stays exact across restarts, gaps, and bucket boundaries. On the frontend, mark `"Connected now"` / `"CPU now"` / `"Memory now"` as `"—"` (or warn in `#status`) when `Date.now() / 1000 - last.at > 180`.

---

### 2. Write-Policy Process CPU & Memory Silently Omitted on Linux (P1)

**Files:** [`stats/relay_stats.py`](../stats/relay_stats.py#L38), [`stats/relay_stats.py`](../stats/relay_stats.py#L108-L118), [`policy/ephemeral_only.py`](../policy/ephemeral_only.py#L1)

[`stats/relay_stats.py`](../stats/relay_stats.py#L38) identifies relay processes via `/proc/<pid>/stat`'s `(comm)` field:

```python
RELAY_PROCESSES = ("strfry", "ephemeral_only.")  # as the kernel names them, cut to 15 characters
```

However, [`policy/ephemeral_only.py`](../policy/ephemeral_only.py#L1) begins with `#!/usr/bin/env python3`. When Linux executes `ephemeral_only.py`, `binfmt_script` runs `/usr/bin/env` (briefly setting `comm` to `ephemeral_only.`), and `/usr/bin/env` immediately issues a second `execve("/usr/bin/python3", ["python3", "/app/ephemeral_only.py"])`. That second `execve` overwrites `/proc/<pid>/stat`'s `(comm)` with `(python3)`. As a result, `relay_stat_files()` never matches the running write-policy plugin, omitting its CPU and memory usage.

**Recommendation:**
- Change line 1 of [`policy/ephemeral_only.py`](../policy/ephemeral_only.py#L1) to `#!/usr/bin/python3` (the direct interpreter path in the Alpine image, avoiding the intermediate `env` process; [`tests/test_ephemeral_only.py`](../tests/test_ephemeral_only.py#L21) already invokes `sys.executable` directly so host macOS/Linux tests remain portable), **or** match `/app/ephemeral_only.py` in `/proc/<pid>/cmdline`.

---

### 3. Protect `/data` `tmpfs` (256 MB) and LMDB from Multi-IP Floods (P2)

**Files:** [`compose.yml`](../compose.yml#L47-L50), [`gate/haproxy.cfg`](../gate/haproxy.cfg#L40-L42), [`strfry.conf`](../strfry.conf#L8-L14)

- In [`gate/haproxy.cfg`](../gate/haproxy.cfg#L41), each visitor IP (or IPv6 `/64`) is throttled to `3 MB / 10s` (`18 MB/min`), with **no global bandwidth cap**.
- In [`strfry.conf`](../strfry.conf#L13), ephemeral events live for `ephemeralEventsLifetimeSeconds = 600` (10 minutes), and `maxEventSize` defaults to `65536` bytes.
- Thus, a single visitor can accumulate up to `180 MB` of retained ephemeral events in LMDB, and **just two visitors** sending valid ephemeral events below the throttle can fill the `256m` `/data` `tmpfs` (whose pages also count toward `relay`'s `mem_limit: 512m`).

> [!WARNING]
> Because `strfry`'s default LMDB `mapsize` is 10 TB while `/data` is a `256m` `tmpfs`, exhausting `tmpfs` while writing to `mmap`-backed LMDB pages triggers `SIGBUS` on Linux, crashing `strfry` rather than returning a graceful database-full rejection.

**Recommendations:**
1. **Set an explicit `dbParams.mapsize`** in [`strfry.conf`](../strfry.conf#L5) safely below `256m` (e.g., `209715200` / ~200 MB) so LMDB fails writes cleanly with `MDB_MAP_FULL` instead of `SIGBUS`.
2. **Shorten retention & shrink max event size**: Lower `ephemeralEventsLifetimeSeconds` from `600` to `360` (still above `rejectEphemeralEventsOlderThanSeconds = 300`; Trystero peers listen on live subscriptions and do not need 10 minutes of lookback) and set `maxEventSize = 16384` (Trystero SDP/ICE messages are typically 1–4 KB).
3. **Add a global inbound bandwidth filter** in [`gate/haproxy.cfg`](../gate/haproxy.cfg#L41) (or tighten sustained per-visitor bandwidth, e.g., over a 60s stick-table window rather than 10s so short 22 KB handshake bursts stay fast while 10-minute sustained floods are throttled much lower).

---

### 4. Harden Client-IP Extraction & Path Matching in `gate/haproxy.cfg` (P2)

**Files:** [`gate/haproxy.cfg`](../gate/haproxy.cfg#L25-L39), [`README.md`](../README.md#L54-L56)

```haproxy
http-request set-var(txn.visitor) src,ipmask(32,64)
http-request set-var(txn.visitor) req.hdr_ip(cf-connecting-ip),ipmask(32,64) if { req.hdr(cf-connecting-ip) -m found }
```

1. **Header spoofing behind non-Cloudflare reverse proxies**: [`README.md`](../README.md#L54-L56) warns Caddy users that forgetting to replace `cf-connecting-ip` will lump everyone into one visitor. In practice, because Caddy and Nginx do not strip `CF-Connecting-IP` by default, **forgetting to change it allows any client to send random `CF-Connecting-IP` values on each request and bypass both the 200-connection cap and the bandwidth limiter**. Documenting that a non-Cloudflare proxy must overwrite/strip the chosen real-IP header (or driving the trusted header name via an environment variable in HAProxy, e.g. `"${REAL_IP_HEADER}"`, defaulting to empty/`src` unless `public` profile or configured) eliminates this footgun.
2. **Validate parsed IP & normalize paths**:
   - Guard the header override with `if { req.hdr_ip(cf-connecting-ip) -m found }` rather than `req.hdr(...) -m found`.
   - Add `http-request normalize-uri path-merge-slashes` at the top of `frontend door` so requests like `//metrics` cannot slip past `if { path /metrics }`.

---

### 5. Eliminate Cold-Start Race & Post-Outage Rate Distortion in `relay_stats.py` (P2)

**Files:** [`stats/with_stats.sh`](../stats/with_stats.sh#L6-L11), [`stats/relay_stats.py`](../stats/relay_stats.py#L171-L182)

1. **Cold-start crash**: [`stats/with_stats.sh`](../stats/with_stats.sh#L6-L11) starts `relay_stats.py` in the background *before* `exec /app/strfry`, and `collect_forever()` calls its initial `before, _, _ = measure()` **outside** `try ... except OSError:`. If Python queries `127.0.0.1:7777/metrics` milliseconds before `strfry` binds `:7777`, the entire stats process (including `ThreadingHTTPServer` on `:7778`) crashes and sleeps for `RETRY_SECONDS=5`.
2. **Post-outage rate division bug**: When `measure()` fails for several minutes (`except OSError: continue`), `before` remains pinned to the pre-outage timestamp. Once `strfry` comes back after a restart (`now.events < before.events`), `make_sample(before, now, ...)` divides at most 1 minute of post-restart counters (`grown()` returns `now.events`) by the full multi-minute `elapsed = now.at - before.at`, under-reporting post-restart message and CPU rates proportionally to the outage length.

**Recommendation:**
- Wrap the initial `measure()` in a short retry loop catching `OSError` (after `ThreadingHTTPServer` has started, so `/stats/` answers immediately from existing SQLite history even while `strfry` is starting).
- In `collect_forever()`, if `now.at - before.at > 2 * SAMPLE_SECONDS` (one or more missed intervals) and counters reset (`now.events < before.events` or `now.cpu_seconds < before.cpu_seconds`), treat `now` as a fresh baseline (`before = now; continue`) rather than computing a smeared rate across the gap.

---

### 6. `/stats/` Privacy, Offline Resilience, SQLite WAL & HTTP Hardening (P3)

**Files:** [`stats/page.html`](../stats/page.html#L79-L84), [`stats/page.js`](../stats/page.js#L31-L32), [`stats/relay_stats.py`](../stats/relay_stats.py#L208-L227)

- **Third-party CDN leak & silent failure**: Loading D3 from `https://cdn.jsdelivr.net/...` reveals the viewer's IP and the relay's hostname (via `Referer`) to a third party, and breaks private SSH-tunneled viewing ([`scripts/stats.sh`](../scripts/stats.sh)) when offline or behind strict content blockers. Moreover, `const whole = d3.format(",.0f")` executes at top level in [`stats/page.js`](../stats/page.js#L31), so if `d3` fails to load, `page.js` throws an uncaught `ReferenceError` before `refreshAndReport()` runs, leaving `<p id="status">Loading</p>` stuck indefinitely.
  - *Fix*: Vendor `d3.min.js` (or a zero-dependency SVG polyline/axis helper — the chart uses only linear scales, ticks, and an SVG line) directly in `stats/`, or at minimum add `<meta name="referrer" content="no-referrer">` and check `typeof d3 !== "undefined"` before top-level calls.
- **Single-point chart visibility**: When `merged` contains a single row, `lineChart()` emits a zero-length `<path d="M...">` with `fill="none"` and default `butt` linecaps, rendering an empty chart. Adding `stroke-linecap="round"` (or rendering a dot when `points.length === 1`) makes single-bucket history visible.
- **HTTP headers & socket timeout**: Add `Handler.timeout = 10` on `Handler` and include `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer` in `Handler.reply()`.
- **SQLite WAL mode**: Execute `PRAGMA journal_mode = WAL` once during startup in `main()` in [`stats/relay_stats.py`](../stats/relay_stats.py#L223-L224) so concurrent `/samples.json` readers and the 1-minute writer never contend on rollback-journal locks.

---

### 7. Container Portability, Scripts & Test Coverage Polish (P3)

- **Declare `ulimits.nofile` in [`compose.yml`](../compose.yml)**: [`strfry.conf`](../strfry.conf#L21) requires `nofiles = 65536` and [`gate/haproxy.cfg`](../gate/haproxy.cfg#L4) sets `maxconn 20000` (~40k FDs), while both services drop `CAP_SYS_RESOURCE` (`cap_drop: [ALL]`). Adding `ulimits: { nofile: { soft: 65536, hard: 65536 } }` prevents startup failures on Linux hosts whose Docker daemon defaults to a lower hard `nofile` limit.
- **Pin `cloudflared` image version**: Unlike [`Dockerfile`](../Dockerfile#L2) (pinned by tag + digest), [`compose.yml`](../compose.yml#L55) and [`scripts/open_tunnel.sh`](../scripts/open_tunnel.sh#L22) pull `cloudflare/cloudflared:latest` for the container holding `TUNNEL_TOKEN`. Pinning a specific version/digest prevents unexpected breaking updates during `deploy.sh`.
- **Exclude loopback sockets in `open_connections()`**: In [`stats/relay_stats.py`](../stats/relay_stats.py#L91-L96), if [`Dockerfile`](../Dockerfile#L15)'s `HEALTHCHECK` (`curl http://127.0.0.1:7777/`) runs at the same instant `measure()` reads `/proc/net/tcp`, the loopback socket matches `state == "01"` and `port == 7777`. Ignoring `local` addresses starting with `0100007F:` (and IPv6 loopback) ensures only connections through `gate` are counted.
- **Defensive plugin type check in [`policy/ephemeral_only.py`](../policy/ephemeral_only.py#L16-L21)**: Following strfry's plugin specification, guard `if request.get("type") != "new":` so unexpected future message types do not raise `KeyError` and break the `stdin`/`stdout` pipe.
- **Deployment script hygiene ([`scripts/deploy.sh`](../scripts/deploy.sh#L16-L20))**:
  - Quote all positional arguments passed across `ssh` consistently (`"${FOLDER@Q}" "${RELAY@Q}" "${STATS@Q}" "${NEIGHBOUR@Q}"`) rather than only `${NEIGHBOUR@Q}`.
  - Pass `--delete` when syncing `e2e/` (or list `e2e/` files explicitly as done for `stats/`) so removed `.ts` files do not linger on the server and get copied by `COPY e2e/*.ts` during remote `selftest` builds.
- **Fresh-clone ergonomics in [`scripts/check.sh`](../scripts/check.sh#L11) & [`README.md`](../README.md#L135-L136)**: `uv run` auto-installs Python tooling on a clean checkout, whereas `npm run --silent check` fails with `sh: tsc: command not found` until `npm ci` has been run. Mention `npm ci` in `README.md` (or guard `[[ -d node_modules ]] || npm ci` in `check.sh`).
- **Fast-fail child crashes & expanded E2E/unit tests ([`e2e/relay.test.ts`](../e2e/relay.test.ts#L30-L40), [`tests/test_relay_stats.py`](../tests/test_relay_stats.py))**:
  - In `firstHeard()`, `once(createInterface(peer.stdout), "line")` hangs until the 15s test timeout if `peer` exits early with an error before printing a line; racing against `once(peer, "exit")` surfaces crashes immediately.
  - Add unit tests for `Handler` HTTP routing (`/`, `/page.js`, `/samples.json`, `404`) and `relay_stat_files()`, plus E2E assertions for NIP-11 (`Accept: application/nostr+json`), events older than 300s (`rejectEphemeralEventsOlderThanSeconds`), and `/stats/samples.json` through `gate`.
