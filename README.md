# trystero-relay

_A small dark room where strangers are introduced._

There is a room with no furniture in it.

People come to it from all over, usually in a hurry, usually because a friend has sent them a link. Each of them carries
a word and a sealed letter. They stand in the dark and say the word, quietly, until somebody else says it back. Then
they trade letters, and they leave together by a door that was not there when they came in, and whatever they say to one
another after that is none of the room's business.

The room does not read the letters. In six minutes it has forgotten that there were any.

You can keep a room like this yourself. You will need a computer that stays awake, and Docker, which is a kind of box
for putting things in so that they don't get out.

## In daylight

By day it looks like this.

[Trystero](https://github.com/dmotz/trystero) is a library that lets web pages talk straight to each other, browser to
browser, with no server in between. This is true of everything except the first few seconds. Two browsers that have
never met have to be introduced, and so Trystero borrows public [Nostr](https://github.com/nostr-protocol/nostr) relays
to do it. They belong to volunteers, who are kind, and whose machines are
[sometimes very tired](https://github.com/dmotz/trystero/issues/217).

This is a relay that does introductions and nothing else. Three of them live here:

- **The doorkeeper** is [HAProxy](https://www.haproxy.org/), in [`gate/`](gate/haproxy.cfg). It lets anybody in, but not
  all at once: 200 connections for each visitor, and 300 KB a second, or 100 if it goes on for more than a few seconds.
  Two people meeting need about 22 KB. It slows the greedy down instead of turning them away, because the greedy are often just a school.
- **The room** is [strfry](https://github.com/hoytech/strfry). A [few lines of Python](policy/ephemeral_only.py) at its
  elbow refuse every message that asks to be kept.
- **The clerk** sits in the corner, in [`stats/`](stats/relay_stats.py). Once a minute the clerk writes down how many
  people are in the room. The clerk does not write down who.

Between them they may use two processors, and they give way when the machine has something better to do.

## Opening the door

```bash
git clone https://github.com/silentpickle/trystero-relay
cd trystero-relay
docker compose up -d --build
```

There is no finished image to download. You build your own room. It listens at `127.0.0.1:7777`, where only you can hear
it.

Browsers will only knock on a `wss://` door, so something has to stand in front and hold the certificate:

- **A Cloudflare Tunnel.** Give it a public hostname that leads to `http://gate:7777`, put `TUNNEL_TOKEN=...` in a file
  called `secrets.env`, and run `docker compose --profile public up -d --build`.
- **Caddy, or whatever you already keep,** on the same machine, pointed at `127.0.0.1:7777`. Then tell the
  doorkeeper which header your proxy writes the visitor's address in: start it with
  `REAL_IP_HEADER=x-forwarded-for docker compose up -d --build`, or set `real_ip_header` in `config.toml` if you use
  the scripts below. If you forget, the doorkeeper will think that everyone in the world is the same person, and will be
  short with them. Name only a header that your proxy always writes itself. A visitor can write the others, and say they
  are anybody.

## Telling people where it is

```js
import { joinRoom } from "trystero";

const room = joinRoom(
  {
    appId: "your-domain.example/your-app",
    password: "something only your app says",
    relayConfig: {
      urls: ["wss://relay.example.com", "wss://another-relay.example", "wss://a-third.example"],
    },
  },
  "the-room",
);
```

Two warnings, and they are the ordinary kind that turn out to matter. `urls` _replaces_ Trystero's own list, and people
who wait in different rooms wait forever, so keep some relays that your older versions already know. And never list only
one. A room can burn down.

## What the clerk wrote down

The book is open at `/stats` on your relay's address. Mine is
[relay.footgun.games/stats](https://relay.footgun.games/stats). It keeps ninety days: how many were there, how many
messages passed, how many were refused, and how hard the machine was breathing.

It can't tell you which apps are using the room. Their names arrive already scrambled.

## Whether it is telling you the truth

```bash
docker compose run --rm --build selftest
```

This makes two people out of nothing, real Trystero peers, and sends them into the room to find each other. It does it
twice, once with Trystero 0.26 and once with 0.27, and then it tries the door with things that ought to be refused. If
it says `fail 0`, the room is a room.

It will test one that is already open, too, from the outside:

```bash
RELAY_URL=wss://relay.example.com docker compose run --rm --no-deps selftest
```

## What the room knows about you

You should always ask this of rooms.

It knows your address on the internet and when you came and went; those are in its logs, which hold 30 MB and then begin
to eat themselves. It hears the word you say, but hashed, so that it is only a noise. It holds your letter, encrypted.
Somebody who already knew the names of your app and your room could work out both, which is what the `password` is for.

It never sees what you say to each other afterwards. It isn't there.

## What the room can't do

- **It can't carry the conversation.** Trystero reckons that
  [10 to 15 in a hundred connections](https://github.com/dmotz/trystero/blob/main/docs/troubleshooting.md) can't be made
  directly, whatever anyone does. Those need a TURN server, such as [coturn](https://github.com/coturn/coturn), and that
  is another building.
- **It can't hold back a crowd.** The doorkeeper knows what to do about one rude visitor. Ten thousand of them, from ten
  thousand addresses, are a matter for whoever stands in front.

## If you would like to use mine

There is one of these at `wss://relay.footgun.games`. It is young, it is one small machine, and it promises nothing. Put
it in a list with others, and you may knock.

## Keeping one on somebody else's computer

Say which machine in a file called `config.local.toml`. Git will pretend not to have seen it.

```toml
[deploy]
host = "you@your-server"
```

| Command                         | What happens                                                                |
| ------------------------------- | --------------------------------------------------------------------------- |
| `scripts/deploy.sh`             | Copies it there, builds it, starts it, and runs the self-test               |
| `scripts/open_tunnel.sh login`  | Prints a link. Approve it in any browser, on any device                     |
| `scripts/open_tunnel.sh finish` | Makes the tunnel and its address (`hostname` in `config.toml`); then deploy |
| `scripts/stats.sh`              | Opens the clerk's book over SSH, for a relay that isn't public              |
| `scripts/check.sh`              | Static analysis, if you have been changing things                           |
| `scripts/test.sh`               | Every test, on a relay of its own that is gone afterwards                   |

The scripts want [uv](https://docs.astral.sh/uv/) and, for `check.sh`, Node 26 and
[ShellCheck](https://www.shellcheck.net/). It fetches the Node packages itself the first time.

Why each thing is the way it is, told plainly, with the mistakes left in: [docs/DESIGN.md](docs/DESIGN.md).

## Where the names come from

In 1966 Thomas Pynchon wrote [_The Crying of Lot 49_](https://en.wikipedia.org/wiki/The_Crying_of_Lot_49), in which a
woman begins to suspect that there is another postal service underneath the ordinary one, very old and very quiet,
called the Tristero. She sees its sign everywhere: a post horn with a mute in it. The book does not say whether she is
right.

The library took the name. This is one of its post offices. If you find a muted post horn drawn on your wall, that
wasn't us.

## Other rooms

People have been building these for as long as there have been strangers. If this one isn't yours, try:

- [`@trystero-p2p/ws-relay`](https://github.com/dmotz/trystero/blob/main/docs/signaling.md), Trystero's own. It is
  smaller, and it only knows people whose apps were made for it
- [tracker](https://github.com/construct-space/tracker), for apps that use Trystero's BitTorrent strategy
- [strfry-ratelimit](https://github.com/kojira/strfry-ratelimit), if you already keep a strfry relay and Trystero has
  found it
- Any public Nostr relay that will pass on a message without keeping it. That is all this is, underneath the coat

## Further reading, and thanks

- [Trystero](https://trystero.dev), by Dan Motzenbecker, and its guide to
  [signaling and relays](https://github.com/dmotz/trystero/blob/main/docs/signaling.md)
- [awesome-trystero](https://github.com/jeremyckahn/awesome-trystero), Jeremy Kahn's list of things people have made
  with it
- [strfry](https://github.com/hoytech/strfry), by Doug Hoyte, and the [Docker image](https://github.com/dockur/strfry)
  this one is built on
- [NIP-01](https://github.com/nostr-protocol/nips/blob/master/01.md), which says what an ephemeral event is: one that
  nobody is expected to keep
- [WebRTC](https://developer.mozilla.org/en-US/docs/Web/API/WebRTC_API), which is the door that wasn't there before
- [werift](https://github.com/shinyoshiaki/werift-webrtc), which lets the self-test's two people exist without browsers
- [D3](https://d3js.org), which draws the clerk's lines
- [HAProxy's manual](https://docs.haproxy.org/3.2/configuration.html), which is longer than most novels
- [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)

## License

[MIT](LICENSE), for everything here. strfry is [GPL-3.0](https://github.com/hoytech/strfry/blob/master/LICENSE), and the
image you build has strfry in it, so if you give that image to somebody else, strfry's terms go with it. The copy of D3 in
[`stats/vendor/`](stats/vendor/) is under [its own license](stats/vendor/LICENSE-d3).
