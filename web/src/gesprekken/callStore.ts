// Bellen in Gesprekken (docs/gesprekken.md, "Bellen"): WebRTC tussen de browsers. In een groep
// belt iedereen met iedereen (mesh): goed tot een handvol mensen. Het platform geeft alleen de
// signalen door via de live stroom (call.signal) en POST .../oproep/signaal.
//
// Wie erbij komt (opnemen), stuurt een offer naar elke deelnemer die er al is; wie er al zat,
// antwoordt alleen. Zo bellen er nooit twee elkaar tegelijk op. ICE-kandidaten gaan los mee
// (trickle) en wachten tot de verbinding de beschrijving van de ander heeft.
//
// Eén oproep tegelijk; de toestand staat in deze module (buiten React), zodat het belscherm
// blijft staan als je naar een andere pagina gaat.

import { appBridge } from "../api";
import { liveEvents, type ServerEvent } from "../events";
import { chat, type CallInfo, type Joined } from "./api";

export type Phase = "idle" | "incoming" | "outgoing" | "active";

export interface Peer {
  id: string;
  name: string;
  pc: RTCPeerConnection;
  stream: MediaStream | null;
  state: RTCPeerConnectionState;
  /** ICE-kandidaten die aankwamen voor de beschrijving van de ander */
  pending: RTCIceCandidateInit[];
}

export interface Incoming {
  roomId: string;
  callId: string;
  media: "audio" | "video";
  from: string;
  title: string;
  group: boolean;
}

export interface CallState {
  phase: Phase;
  roomId: string | null;
  callId: string | null;
  media: "audio" | "video";
  title: string;
  local: MediaStream | null;
  peers: Peer[];
  micOn: boolean;
  camOn: boolean;
  sharing: boolean;
  incoming: Incoming | null;
  /** Waarom de oproep stopte (voor één melding), of een fout */
  ended: string | null;
  startedAt: number | null;
}

const IDLE: CallState = {
  phase: "idle",
  roomId: null,
  callId: null,
  media: "audio",
  title: "",
  local: null,
  peers: [],
  micOn: true,
  camOn: true,
  sharing: false,
  incoming: null,
  ended: null,
  startedAt: null,
};

let state: CallState = IDLE;
const listeners = new Set<() => void>();
const peers = new Map<string, Peer>();
let ice: RTCIceServer[] = [];
let beat: ReturnType<typeof setInterval> | null = null;
let names: Record<string, string> = {};
let screen: MediaStream | null = null;

function set(patch: Partial<CallState>): void {
  state = { ...state, ...patch, peers: [...peers.values()] };
  for (const l of listeners) l();
}

export function getState(): CallState {
  return state;
}

export function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

/** Namen van de leden, zodat een tegel weet wie het is (de pagina geeft ze door). */
export function setNames(more: Record<string, string>): void {
  names = { ...names, ...more };
}

async function media(kind: "audio" | "video"): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("no_media");
  try {
    return await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true },
      video:
        kind === "video"
          ? { width: { ideal: 1280 }, height: { ideal: 720 } }
          : false,
    });
  } catch (e) {
    // Geen camera (of geweigerd): dan toch met geluid
    if (kind === "video")
      return navigator.mediaDevices.getUserMedia({ audio: true, video: false });
    throw e;
  }
}

function peer(id: string): Peer {
  const existing = peers.get(id);
  if (existing) return existing;
  const pc = new RTCPeerConnection({ iceServers: ice });
  const p: Peer = {
    id,
    name: names[id] ?? "",
    pc,
    stream: null,
    state: "new",
    pending: [],
  };
  peers.set(id, p);
  for (const track of state.local?.getTracks() ?? [])
    pc.addTrack(track, state.local!);
  pc.onicecandidate = (e) => {
    if (e.candidate && state.roomId)
      void chat
        .signal(state.roomId, id, "ice", e.candidate.toJSON())
        .catch(() => {});
  };
  pc.ontrack = (e) => {
    p.stream = e.streams[0] ?? new MediaStream([e.track]);
    set({});
  };
  pc.onconnectionstatechange = () => {
    p.state = pc.connectionState;
    if (pc.connectionState === "connected" && state.phase !== "active")
      set({ phase: "active", startedAt: Date.now() });
    else set({});
    // Na een netwerkwissel (wifi → 4G): ICE opnieuw proberen
    if (pc.connectionState === "failed" && pc.restartIce) pc.restartIce();
  };
  pc.onnegotiationneeded = null;
  return p;
}

async function offerTo(id: string, restart = false): Promise<void> {
  const p = peer(id);
  const offer = await p.pc.createOffer(
    restart ? { iceRestart: true } : undefined,
  );
  await p.pc.setLocalDescription(offer);
  if (state.roomId)
    await chat.signal(state.roomId, id, "offer", {
      type: offer.type,
      sdp: offer.sdp,
    });
}

function drop(id: string): void {
  const p = peers.get(id);
  if (!p) return;
  p.pc.close();
  peers.delete(id);
}

function teardown(reason: string | null): void {
  if (beat) clearInterval(beat);
  beat = null;
  for (const id of [...peers.keys()]) drop(id);
  state.local?.getTracks().forEach((t) => t.stop());
  screen?.getTracks().forEach((t) => t.stop());
  screen = null;
  stopRing();
  const incoming = state.incoming;
  state = { ...IDLE, incoming, ended: reason };
  set({});
}

function joinedNow(j: Joined, roomId: string, title: string): void {
  ice = j.ice_servers;
  set({ roomId, callId: j.call.id, media: j.call.media, title });
  if (beat) clearInterval(beat);
  beat = setInterval(() => {
    if (state.roomId)
      void chat.heartbeat(state.roomId).catch(() => teardown("gone"));
  }, 10_000);
}

/** Bellen vanuit een gesprek. */
export async function start(
  roomId: string,
  kind: "audio" | "video",
  title: string,
): Promise<void> {
  if (state.phase !== "idle") return;
  set({
    phase: "outgoing",
    roomId,
    title,
    media: kind,
    ended: null,
    micOn: true,
    camOn: kind === "video",
  });
  try {
    const local = await media(kind);
    set({ local, camOn: local.getVideoTracks().length > 0 });
    const j = await chat.startCall(roomId, kind);
    joinedNow(j, roomId, title);
    // Liep er al een oproep (iemand anders belde net), dan doen we mee: offers naar wie er is
    for (const id of j.participants) await offerTo(id);
    if (j.participants.length) set({ phase: "active", startedAt: Date.now() });
    else startRing("out");
  } catch (e) {
    teardown(errorCode(e));
  }
}

/** De oproep die binnenkomt opnemen. */
export async function answer(): Promise<void> {
  const inc = state.incoming;
  if (!inc) return;
  if (state.phase !== "idle") await hangUp();
  stopRing();
  set({
    incoming: null,
    phase: "outgoing",
    roomId: inc.roomId,
    title: inc.title,
    media: inc.media,
    ended: null,
  });
  try {
    const local = await media(inc.media);
    set({ local, camOn: local.getVideoTracks().length > 0, micOn: true });
    const j = await chat.answer(inc.roomId);
    joinedNow(j, inc.roomId, inc.title);
    for (const id of j.participants) await offerTo(id);
    set({ phase: "active", startedAt: Date.now() });
  } catch (e) {
    if (state.roomId) void chat.hangUp(state.roomId).catch(() => {});
    teardown(errorCode(e));
  }
}

export async function decline(): Promise<void> {
  const inc = state.incoming;
  stopRing();
  set({ incoming: null });
  if (inc) await chat.decline(inc.roomId).catch(() => {});
}

export async function hangUp(): Promise<void> {
  const roomId = state.roomId;
  teardown(null);
  if (roomId) await chat.hangUp(roomId).catch(() => {});
}

export function toggleMic(): void {
  const on = !state.micOn;
  state.local?.getAudioTracks().forEach((t) => (t.enabled = on));
  set({ micOn: on });
}

export function toggleCam(): void {
  const on = !state.camOn;
  state.local?.getVideoTracks().forEach((t) => (t.enabled = on));
  set({ camOn: on });
}

/** Je scherm delen in plaats van de camera (alleen in een video-oproep). */
export async function toggleScreen(): Promise<void> {
  const camera = state.local?.getVideoTracks()[0] ?? null;
  if (!camera) return;
  if (screen) {
    screen.getTracks().forEach((t) => t.stop());
    screen = null;
    replaceVideo(camera);
    set({ sharing: false });
    return;
  }
  if (!navigator.mediaDevices?.getDisplayMedia) return;
  try {
    screen = await navigator.mediaDevices.getDisplayMedia({ video: true });
  } catch {
    return; // geweigerd
  }
  const track = screen.getVideoTracks()[0];
  track.onended = () => {
    if (screen) void toggleScreen();
  };
  replaceVideo(track);
  set({ sharing: true });
}

function replaceVideo(track: MediaStreamTrack): void {
  for (const p of peers.values()) {
    const sender = p.pc.getSenders().find((s) => s.track?.kind === "video");
    void sender?.replaceTrack(track);
  }
}

export function screenStream(): MediaStream | null {
  return screen;
}

function errorCode(e: unknown): string {
  if (e instanceof DOMException) {
    if (e.name === "NotAllowedError") return "denied";
    if (e.name === "NotFoundError") return "no_device";
  }
  if (e instanceof Error && e.message === "no_media") return "no_media";
  return "failed";
}

// --- signalen van de server -----------------------------------------------------------------

async function onSignal(
  from: string,
  kind: string,
  data: Record<string, unknown>,
): Promise<void> {
  if (state.phase === "idle") return;
  const p = peer(from);
  if (kind === "offer") {
    await p.pc.setRemoteDescription(
      data as unknown as RTCSessionDescriptionInit,
    );
    const answer = await p.pc.createAnswer();
    await p.pc.setLocalDescription(answer);
    if (state.roomId)
      await chat.signal(state.roomId, from, "answer", {
        type: answer.type,
        sdp: answer.sdp,
      });
  } else if (kind === "answer") {
    if (p.pc.signalingState === "have-local-offer")
      await p.pc.setRemoteDescription(
        data as unknown as RTCSessionDescriptionInit,
      );
  } else if (kind === "ice") {
    if (!p.pc.remoteDescription) {
      p.pending.push(data as RTCIceCandidateInit);
      return;
    }
    await p.pc.addIceCandidate(data as RTCIceCandidateInit).catch(() => {});
    return;
  }
  // Wat er bleef liggen tot de beschrijving er was
  for (const c of p.pending.splice(0))
    await p.pc.addIceCandidate(c).catch(() => {});
}

function onEvent(event: ServerEvent): void {
  const d = event.data as Record<string, unknown>;
  const roomId = String(d.room_id ?? "");
  switch (event.type) {
    case "call.ring": {
      const from = d.from as { id: string; display_name: string };
      if (state.roomId === roomId) return; // ik belde zelf
      set({
        incoming: {
          roomId,
          callId: String(d.call_id),
          media: d.media === "video" ? "video" : "audio",
          from: from.display_name,
          title: String(d.title ?? from.display_name),
          group: Boolean(d.group),
        },
      });
      startRing("in");
      // In de Android-app: naar het tabblad Gesprekken springen
      appBridge()?.postMessage("ring");
      return;
    }
    case "call.joined":
      if (state.roomId === roomId && state.callId === d.call_id) {
        names[String(d.user_id)] = String(d.display_name ?? "");
        stopRing();
        set({ phase: "active", startedAt: state.startedAt ?? Date.now() });
      }
      return;
    case "call.left":
      if (state.roomId === roomId) {
        drop(String(d.user_id));
        set({});
      }
      return;
    case "call.declined":
      if (
        state.roomId === roomId &&
        state.phase === "outgoing" &&
        peers.size === 0
      )
        set({ ended: "declined" });
      return;
    case "call.signal":
      if (state.roomId === roomId && state.callId === d.call_id)
        void onSignal(
          String(d.from),
          String(d.kind),
          (d.data ?? {}) as Record<string, unknown>,
        ).catch(() => {});
      return;
    case "call.ended":
      if (state.incoming?.callId === d.call_id) {
        stopRing();
        set({ incoming: null });
      }
      if (state.callId === d.call_id) teardown(String(d.reason ?? "hangup"));
      return;
  }
}

let started = false;

/** Eén keer, door het belscherm: luisteren naar oproepen, en kijken of er al één overgaat. */
export function listen(me: string): () => void {
  if (started) return () => {};
  started = true;
  const off = liveEvents.subscribe(onEvent);
  void chat
    .calls()
    .then((list: CallInfo[]) => {
      const ringing = list.find(
        (c) =>
          c.participants.length === 1 &&
          c.started_by !== me &&
          state.phase === "idle",
      );
      if (ringing && !state.incoming) {
        set({
          incoming: {
            roomId: ringing.room_id,
            callId: ringing.id,
            media: ringing.media,
            from: names[ringing.started_by] ?? "",
            title: names[ringing.started_by] ?? "",
            group: false,
          },
        });
      }
    })
    .catch(() => {});
  return () => {
    started = false;
    off();
  };
}

export function clearEnded(): void {
  set({ ended: null });
}

// --- beltoon (WebAudio, geen bestand nodig) -------------------------------------------------

let ringCtx: AudioContext | null = null;
let ringTimer: ReturnType<typeof setInterval> | null = null;

function beep(
  ctx: AudioContext,
  freq: number,
  at: number,
  length: number,
): void {
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.frequency.value = freq;
  gain.gain.setValueAtTime(0.0001, at);
  gain.gain.exponentialRampToValueAtTime(0.15, at + 0.02);
  gain.gain.exponentialRampToValueAtTime(0.0001, at + length);
  osc.connect(gain).connect(ctx.destination);
  osc.start(at);
  osc.stop(at + length + 0.05);
}

function startRing(kind: "in" | "out"): void {
  stopRing();
  try {
    ringCtx = new AudioContext();
  } catch {
    return;
  }
  const play = () => {
    if (!ringCtx) return;
    const t0 = ringCtx.currentTime;
    if (kind === "in") {
      beep(ringCtx, 880, t0, 0.35);
      beep(ringCtx, 660, t0 + 0.45, 0.35);
    } else {
      beep(ringCtx, 425, t0, 1.0);
    }
  };
  play();
  ringTimer = setInterval(play, kind === "in" ? 2000 : 4000);
}

function stopRing(): void {
  if (ringTimer) clearInterval(ringTimer);
  ringTimer = null;
  void ringCtx?.close().catch(() => {});
  ringCtx = null;
}

/** 75 → "01:15", 3725 → "1:02:05" */
export function duration(seconds: number): string {
  const s = Math.max(0, seconds);
  const two = (n: number) => String(n).padStart(2, "0");
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${two(m)}:${two(s % 60)}`;
}
