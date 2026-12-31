// Drives a running relay the way apps do: RELAY_URL=ws://127.0.0.1:7777 npm test
// Each peer is its own process and knows no other relay, so if they meet, this relay introduced them.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { once } from "node:events";
import { createInterface } from "node:readline";
import { test, type TestContext } from "node:test";
import { schnorr } from "@noble/secp256k1";

const RELAY_URL = process.env.RELAY_URL ?? "ws://127.0.0.1:7777";
const RELAY_PAGE = RELAY_URL.replace(/^ws/, "http");
const TIMEOUT_MS = 15_000;
const ANSWER_MS = 5000;
const MS_PER_S = 1000;
const TEXT_NOTE = 1;
const EPHEMERAL = 20_000;
const NOT_FOUND = 404;
/** A device clock this slow is refused by strfry's defaults and accepted here. */
const SLOW_CLOCK_S = 120;
/** Past rejectEphemeralEventsOlderThanSeconds in strfry.conf. */
const TOO_OLD_S = 330;

// Nothing below can pass without an answer here, so say so at once.
await fetch(RELAY_PAGE, { signal: AbortSignal.timeout(ANSWER_MS) }).catch((cause: unknown) => {
  throw new Error(`no relay answers at ${RELAY_URL}`, { cause });
});

/** Start a peer and resolve with the first line it prints: the other peer's greeting. */
async function firstHeard(t: TestContext, script: string, room: string, greeting: string) {
  const peer = spawn(process.execPath, [script, RELAY_URL, room, greeting], {
    cwd: import.meta.dirname,
    stdio: ["ignore", "pipe", "inherit"],
  });
  t.after(() => peer.kill());
  const line = once(createInterface(peer.stdout), "line", { signal: t.signal });
  const died = once(peer, "exit", { signal: t.signal }).then(([code]) => {
    throw new Error(`${script} stopped before it heard anything (exit code ${String(code)})`);
  });
  const [heard] = (await Promise.race([line, died])) as [string];
  return heard;
}

for (const script of ["peer.ts", "peer-026.ts"]) {
  test(`${script}: two peers meet and talk`, { timeout: TIMEOUT_MS }, async (t) => {
    const room = randomUUID();
    const heard = await Promise.all([
      firstHeard(t, script, room, "from-a"),
      firstHeard(t, script, room, "from-b"),
    ]);
    assert.deepEqual(heard, ["from-b", "from-a"]);
  });
}

const toHex = (bytes: Uint8Array): string => Buffer.from(bytes).toString("hex");

async function signedEvent(kind: number, ageSeconds: number) {
  const { secretKey, publicKey } = schnorr.keygen();
  const pubkey = toHex(publicKey);
  const created_at = Math.floor(Date.now() / MS_PER_S) - ageSeconds;
  const serialized = JSON.stringify([0, pubkey, created_at, kind, [], ""]);
  const id = new Uint8Array(
    await crypto.subtle.digest("SHA-256", new TextEncoder().encode(serialized)),
  );
  const sig = toHex(await schnorr.signAsync(id, secretKey));
  return { id: toHex(id), pubkey, created_at, kind, tags: [], content: "", sig };
}

/** Publish one event and return the relay's answer: [accepted, reason]. */
async function publish(t: TestContext, kind: number, ageSeconds = 0): Promise<[boolean, string]> {
  const socket = new WebSocket(RELAY_URL);
  t.after(() => {
    socket.close();
  });
  await once(socket, "open", { signal: t.signal });
  const event = await signedEvent(kind, ageSeconds);
  socket.send(JSON.stringify(["EVENT", event]));
  const [message] = (await once(socket, "message", { signal: t.signal })) as [MessageEvent<string>];
  const [type, id, accepted, reason] = JSON.parse(message.data) as [
    string,
    string,
    boolean,
    string,
  ];
  assert.deepEqual([type, id], ["OK", event.id]);
  return [accepted, reason];
}

test("an ephemeral event is accepted", { timeout: TIMEOUT_MS }, async (t) => {
  assert.deepEqual(await publish(t, EPHEMERAL), [true, ""]);
});

test("a device with a slow clock is accepted", { timeout: TIMEOUT_MS }, async (t) => {
  assert.deepEqual(await publish(t, EPHEMERAL, SLOW_CLOCK_S), [true, ""]);
});

test("an old event is refused", { timeout: TIMEOUT_MS }, async (t) => {
  const [accepted, reason] = await publish(t, EPHEMERAL, TOO_OLD_S);
  assert.equal(accepted, false);
  assert.match(reason, /^invalid: /);
});

test("a stored post is refused", { timeout: TIMEOUT_MS }, async (t) => {
  const [accepted, reason] = await publish(t, TEXT_NOTE);
  assert.equal(accepted, false);
  assert.match(reason, /^blocked: /);
});

test("the relay describes itself", async () => {
  const response = await fetch(RELAY_PAGE, { headers: { Accept: "application/nostr+json" } });
  const { name } = (await response.json()) as { name: string };
  assert.equal(name, "Trystero relay");
});

test("the stats answer through the gate", async () => {
  const response = await fetch(new URL("/stats/samples.json", RELAY_PAGE));
  assert.deepEqual(Object.keys((await response.json()) as object).sort(), [
    "latest",
    "merged",
    "now",
    "totals",
  ]);
});

test("the raw totals are not public", async () => {
  const response = await fetch(new URL("/metrics", RELAY_PAGE));
  assert.equal(response.status, NOT_FOUND);
});
