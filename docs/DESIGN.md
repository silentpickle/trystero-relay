# Design

## A Nostr relay, not ws-relay

Trystero's own `@trystero-p2p/ws-relay` is smaller, but only apps configured for that package can use it. The default
`trystero` package speaks Nostr, so a Nostr relay works with apps already in people's hands, once they list its address.
strfry is the relay: it is one process, it expires ephemeral events itself, and it takes a write-policy plugin.

## Ephemeral events only

Trystero hashes each room topic to a kind from 20000 to 29999, Nostr's ephemeral range, and sends nothing else. The
write policy refuses every other kind, so nobody can store posts here and there is nothing to moderate.

The refusal starts with `blocked:`, which Trystero reads as "never use this relay again". No Trystero event may get that
answer.

## The gate

strfry has no limit per visitor, so HAProxy stands in front and slows each address down before its messages reach
strfry. **Rejected:** refusing fast senders in the write policy. By then strfry has already checked the message's
signature and queued it, so refusals cost as much as acceptances: on 2026-12-28, with one address flooding, another
visitor waited 3.6 seconds for an answer. With the gate the same wait was about 5 ms, and under half a second at worst.

The gate slows and does not refuse, because one address is often a household, a school or a phone network, and a refused
message would make Trystero leave the relay alone for a minute or more. It does not stop a flood from many addresses;
that is left to Cloudflare.

There are two limits per visitor. 300 KB/s over ten seconds lets a crowd behind one address arrive together. 100 KB/s
over a minute is what decides how much of the database one visitor can fill (see [Nothing on disk](#nothing-on-disk)).
**Rejected:** one limit for everybody together, because a single flood would then slow every visitor.

An address in a header is believed only where a proxy is known to write it. The gate listens on two ports. Only
containers beside it reach 7777, where the tunnel comes in, and there Cloudflare's `cf-connecting-ip` counts. Everything
from the machine itself comes in at 7780, where no header counts until `REAL_IP_HEADER` names one. Before, the gate
believed `cf-connecting-ip` from anybody, and Caddy and nginx pass that header on, so behind them a visitor could be
somebody new with every request and never meet a limit. The gate tells strfry the address it settled on in `x-visitor`.

## Slow clocks

Trystero stamps events with the device's clock. strfry refuses ephemeral events older than 60 seconds by default, so a
device running two minutes slow could not join. Here the limit is 300 seconds. This helps only part of the way: the
other peer's subscription also filters by time (dmotz/trystero issue 219).

## Nothing on disk

Events expire within minutes, so compose keeps the database in memory and the rest of the container is read-only. A
restart loses nothing that matters: Trystero reconnects and announces again.

The 256 MB must not fill. strfry then refuses every message, and at its next cleanup, which cannot be saved either, it
aborts and starts again empty (tried on 2026-12-29). So events are kept for 6 minutes, just past the 5 that a slow clock
may need, and the gate holds a visitor to 100 KB/s. One visitor fills at most about 50 MB, counting strfry's indexes.
**Rejected:** `dbParams.mapsize` below 256 MB. It was tried too, and strfry aborts in the same cleanup, only sooner.
**Rejected:** a smaller `maxEventSize`. It limits each message but not the total, and a refused handshake makes Trystero
leave the relay alone.

## Two settings files

`strfry.conf` holds how the relay behaves, because strfry reads only its own format. `config.toml` holds how it is
deployed, and `config.local.toml` which machine it goes to. Git ignores the second: behind a tunnel, the machine's
address is worth keeping quiet.

## Stats

strfry counts messages by itself, so `stats/` reads those totals once a minute and keeps the differences in SQLite.
**Rejected:** Prometheus with Grafana, which would use more memory than the relay. strfry does not count connections,
CPU or memory, so the helper runs in the relay's container and reads them from `/proc`; that needs no access to Docker.
A connection is any open line to the relay, so the gate closes its own after each plain request. Otherwise the line left
open by a health check, about 15 seconds in every 30, looks like a visitor. The container's own health check comes from
loopback, which is not counted. A fault in the helper does not stop the
relay, and it is started again. **Rejected:** a container of its own that shares the
relay's network and processes. When the relay restarts, Docker tries that container too early, once, and leaves it down.

If the relay restarts while readings are being missed, its new totals cover an unknown time, so the first reading after
only marks where to count from. Totals on the page are added up from the minutes themselves, not from the chart's merged
points, which may each stand for one minute or for hours.

The page is public at `/stats/`, because it shows totals and nothing about visitors; restarting or changing the relay is
done on the server. It shares the relay's CPU, so strangers must not be able to make it work hard: it offers four time
ranges, works each out once a minute at most, and the gate lets four requests through at a time and 60 per visitor in
ten seconds.

D3 is served from here rather than from a CDN, so nobody else learns who reads the page, and it works over
`scripts/stats.sh` without the internet.

strfry also serves its raw totals at `/metrics` on the relay's own port. The gate hides that address from outside.

## Two CPUs at most

The server it was made for has other things to do, some of them important. The relay may use 1.3 CPUs with its stats
helper, the tunnel 0.4 and the gate 0.3. Each also has about a third of Docker's default CPU weight, so when the machine
is full the other projects go first.
