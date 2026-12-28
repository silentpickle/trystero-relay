/** What the test passes to a peer process, and the app name both peers share. */

export const APP_ID = "trystero-relay/e2e";

const FIRST_ARGUMENT = 2;

export function peerArguments(): { relayUrl: string; roomId: string; greeting: string } {
  const [relayUrl, roomId, greeting] = process.argv.slice(FIRST_ARGUMENT);
  if (relayUrl === undefined || roomId === undefined || greeting === undefined) {
    throw new Error("usage: node peer.ts <relay url> <room> <greeting>");
  }
  return { relayUrl, roomId, greeting };
}
