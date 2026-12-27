/** One recording of the microphone as the server reads it: WAV, 16 kHz, one channel, 16 bit. The sound stands in this page's memory only. */
const RATE = 16_000;

/** The samples (-1 to 1) as a WAV file. */
export function wav(samples: Float32Array): Blob {
  const out = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const word = (at: number, text: string) => [...text].forEach((c, i) => out.setUint8(at + i, c.charCodeAt(0)));
  word(0, "RIFF"); out.setUint32(4, 36 + samples.length * 2, true); word(8, "WAVEfmt "); out.setUint32(16, 16, true);
  out.setUint16(20, 1, true); out.setUint16(22, 1, true); out.setUint32(24, RATE, true); out.setUint32(28, RATE * 2, true); out.setUint16(32, 2, true); out.setUint16(34, 16, true);
  word(36, "data"); out.setUint32(40, samples.length * 2, true);
  samples.forEach((s, i) => { const v = Math.max(-1, Math.min(1, s)); out.setInt16(44 + i * 2, Math.round(v < 0 ? v * 0x8000 : v * 0x7fff), true); });
  return new Blob([out.buffer], { type: "audio/wav" });
}

export interface Recording { /** Ends it and gives the sound. */ stop: () => Promise<Blob>; /** Ends it and forgets the sound. */ drop: () => void }

/** Starts to listen; the browser asks the person for the microphone the first time. Throws when they do not allow it or there is none. */
export async function record(): Promise<Recording> {
  const from = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
  const off = () => from.getTracks().forEach((t) => t.stop());
  try {
    const machine = new MediaRecorder(from);
    const parts: Blob[] = [];
    machine.ondataavailable = (e) => { if (e.data.size > 0) parts.push(e.data); };
    const ended = new Promise<void>((done) => { machine.onstop = () => done(); });
    machine.start();
    const end = () => { if (machine.state !== "inactive") machine.stop(); };
    return {
      stop: async () => {
        end(); await ended; off();
        // decoding in a context of 16 kHz also brings the sound to 16 kHz
        const sound = await new OfflineAudioContext(1, 1, RATE).decodeAudioData(await new Blob(parts, { type: machine.mimeType }).arrayBuffer());
        return wav(sound.getChannelData(0).subarray(0, RATE * 60));
      },
      drop: () => { machine.ondataavailable = null; end(); off(); },
    };
  } catch (e) { off(); throw e; }
}
