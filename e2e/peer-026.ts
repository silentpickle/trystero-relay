// One Trystero 0.26 peer: node peer-026.ts <relay url> <room> <greeting>
// The same as peer.ts, in the older version's API.

import { joinRoom } from "trystero-026";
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
hello.onMessage = (text) => {
  console.log(text);
};
room.onPeerJoin = () => void hello.send(greeting);
