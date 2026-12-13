// De microfoon voor Jarvis: getUserMedia met echo-onderdrukking (Jarvis hoort zichzelf zo minder),
// omgezet naar 16 kHz mono. Een ScriptProcessor in plaats van een AudioWorklet: werkt overal (ook in
// de WebView van de Android-app) en heeft geen extra module of blob-URL nodig (CSP).

import { Resampler } from "./wav";

export class Mic {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: ScriptProcessorNode | null = null;
  private source: MediaStreamAudioSourceNode | null = null;

  constructor(private readonly onSamples: (samples: Float32Array) => void) {}

  get running(): boolean {
    return this.stream !== null;
  }

  /** De AudioContext staat stil tot de gebruiker ergens klikt (autoplay-regels van de browser). */
  get suspended(): boolean {
    return this.ctx?.state === "suspended";
  }

  async start(): Promise<void> {
    if (this.stream) return;
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("no_mic");
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const ctx = new AudioContext();
    const source = ctx.createMediaStreamSource(stream);
    const node = ctx.createScriptProcessor(4096, 1, 1);
    const resampler = new Resampler(ctx.sampleRate);
    node.onaudioprocess = (e) => {
      const input = e.inputBuffer.getChannelData(0);
      this.onSamples(resampler.push(input));
    };
    source.connect(node);
    // Een ScriptProcessor loopt alleen als hij ergens naartoe gaat; zonder geluid (gain 0)
    const mute = ctx.createGain();
    mute.gain.value = 0;
    node.connect(mute);
    mute.connect(ctx.destination);
    this.ctx = ctx;
    this.stream = stream;
    this.node = node;
    this.source = source;
    if (ctx.state === "suspended") void ctx.resume().catch(() => undefined);
  }

  resume(): void {
    if (this.ctx?.state === "suspended") void this.ctx.resume().catch(() => undefined);
  }

  stop(): void {
    if (this.node) this.node.onaudioprocess = null;
    this.source?.disconnect();
    this.node?.disconnect();
    for (const tr of this.stream?.getTracks() ?? []) tr.stop();
    void this.ctx?.close().catch(() => undefined);
    this.ctx = this.stream = this.node = this.source = null;
  }
}
