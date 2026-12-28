// One Trystero 0.27 peer: node peer.ts <relay url> <room> <greeting>
// Greets every peer it meets and prints what it hears.

import { joinRoom } from "trystero";
import { RTCPeerConnection } from "werift";
import { APP_ID, peerArguments } from "./peer-arguments.ts";

const { relayUrl, roomId, greeting } = peerArguments();
const room = joinRoom(
  {
    appId: APP_ID,
    relayConfig: { urls: [relayUrl] },
    rtcPolyfill: RTCPeerConnection as unknown as typeof globalThis.RTCPeerConnection,
  },
  roomId,
);
const hello = room.makeAction<string>("hello");
hello.onMessage((text) => {
  console.log(text);
});
room.onPeerJoin(() => hello.send(greeting));
