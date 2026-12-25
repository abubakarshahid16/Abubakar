/** The microphone and "Listen". The recording, the server and the browser's voices are stand-ins. */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const { record, readVoice, heard } = vi.hoisted(() => ({ record: vi.fn(), readVoice: vi.fn(), heard: vi.fn() }));
vi.mock("./recording", async (original) => ({ ...(await original<object>()), record }));
vi.mock("../../api/voice", () => ({ readVoice, heard }));

import type { Message } from "../../types/api";
import { wav } from "./recording";
import { Listen, Microphone, spoken } from "./Voice";

const drop = vi.fn();
const onWords = vi.fn(), onSay = vi.fn();
const mic = (open = true) => <Microphone open={open} onWords={onWords} onSay={onSay} />;
const speak = () => screen.findByRole("button", { name: "Speak your question" });

beforeEach(() => {
  vi.resetAllMocks();
  vi.stubGlobal("MediaRecorder", class {});
  vi.stubGlobal("OfflineAudioContext", class {});
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: vi.fn() } });
  readVoice.mockResolvedValue({ ok: true, data: { languages: ["en-GB", "en-US"] } });
  record.mockResolvedValue({ stop: () => Promise.resolve(new Blob(["x"])), drop });
  heard.mockResolvedValue({ ok: true, data: { text: " how many CFCs are late " } });
});
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

it("gives the heard words to the person and never sends them", async () => {
  render(mic());
  fireEvent.click(await speak());
  fireEvent.click(await screen.findByRole("button", { name: "Stop and write what I said" }));
  await waitFor(() => expect(onWords).toHaveBeenCalledWith("how many CFCs are late"));
  expect(heard.mock.calls[0][1]).toBe("en-US");
  expect(onSay).toHaveBeenLastCalledWith(expect.stringContaining("then press Ask"));
});

it("is not there when this computer has no speech tool", async () => {
  readVoice.mockResolvedValue({ ok: true, data: { languages: [] } });
  render(mic());
  await waitFor(() => expect(readVoice).toHaveBeenCalled());
  expect(screen.queryByRole("button")).toBeNull();
});

it("asks again while the server still looks for the tool", async () => {
  vi.useFakeTimers();
  readVoice.mockResolvedValueOnce({ ok: true, data: { languages: [] } });
  render(mic());
  await act(async () => { await vi.advanceTimersByTimeAsync(3100); });
  expect(screen.getByRole("button", { name: "Speak your question" })).toBeInTheDocument();
});

it("forgets a running recording when the panel closes", async () => {
  const { rerender } = render(mic());
  fireEvent.click(await speak());
  await screen.findByRole("button", { name: "Stop and write what I said" });
  rerender(mic(false));
  expect(drop).toHaveBeenCalled();
  expect(heard).not.toHaveBeenCalled();
});

it("says plainly when the microphone is not allowed, nothing was said, or the reading failed", async () => {
  render(mic());
  record.mockRejectedValueOnce(new DOMException("no", "NotAllowedError"));
  fireEvent.click(await speak());
  await waitFor(() => expect(onSay).toHaveBeenLastCalledWith(expect.stringContaining("did not allow the microphone")));
  for (const [answer, words] of [[{ ok: true, data: { text: " " } }, "I heard no words"], [{ ok: false, error: { message: "Try again, or type it." } }, "or type it"]] as const) {
    heard.mockResolvedValueOnce(answer);
    fireEvent.click(await speak());
    fireEvent.click(await screen.findByRole("button", { name: "Stop and write what I said" }));
    await waitFor(() => expect(onSay).toHaveBeenLastCalledWith(expect.stringContaining(words)));
  }
  expect(onWords).not.toHaveBeenCalled();
});

it("stops by itself after a minute", async () => {
  render(mic());
  const button = await speak();
  vi.useFakeTimers();
  await act(async () => { fireEvent.click(button); });
  for (let s = 0; s < 61; s += 1) await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  expect(onWords).toHaveBeenCalled();
});

it("writes a WAV of 16 kHz, one channel, 16 bit", async () => {
  const of = new DataView(await new Promise<ArrayBuffer>((done) => { const r = new FileReader(); r.onload = () => done(r.result as ArrayBuffer); r.readAsArrayBuffer(wav(new Float32Array([0, 1, -1, 2]))); }));
  expect([of.byteLength, of.getUint32(24, true), of.getUint16(22, true), of.getUint16(34, true), of.getUint32(40, true)]).toEqual([52, 16000, 1, 16, 8]);
  expect([44, 46, 48, 50].map((at) => of.getInt16(at, true))).toEqual([0, 32767, -32768, 32767]);
});

const analysis = { headline: "Two questions wait.", cards: [{ title: "Pipe", text: "Alloy steel.", proven: true, questions: [] }], decide: { what: "Fix it.", who: "" }, against: "May change.", evidence: [], unchecked: ["47"] };
const message = { id: "a", role: "assistant", answer_type: "generated", text: "x", analysis } as unknown as Message;

it("reads the doubt aloud too", () => {
  expect(spoken(message).split("\n")).toEqual(["Two questions wait.", "Pipe. Alloy steel.", "To decide: Fix it.", "What speaks against this: May change.", "Not everything in this answer is proven. The marks on the screen show what to check."]);
  expect(spoken({ ...message, analysis: { ...analysis, limits: "One paper was shut.", check_first: "Check first." } } as unknown as Message)).toContain("What I could not check: One paper was shut.\nCheck first.");
  expect(spoken({ ...message, answer_type: "model_unavailable", analysis: undefined } as unknown as Message)).toBe("");
  const rows = [1, 2, 3, 4].map((n) => ({ id: `q${n}`, ref: `CFC-${n}`, title: `Invented ${n}` }));
  expect(spoken({ id: "a", role: "assistant", text: "", answer_type: "metadata", query_records: { summary: "**4 CFCs** overdue.", rows, more: 0 } } as unknown as Message)).toBe("4 CFCs overdue.\nCFC-1, Invented 1\nCFC-2, Invented 2\nCFC-3, Invented 3\nThe rest is on the screen.");
});

it("uses a voice of this computer only", () => {
  const said: { text: string; voice: unknown }[] = [];
  const voice = (localService: boolean) => ({ name: "v", lang: "en-US", localService, default: true });
  const synth = { voices: [voice(false)], getVoices: () => synth.voices, cancel: vi.fn(), speak: (u: (typeof said)[number]) => said.push(u), addEventListener: vi.fn(), removeEventListener: vi.fn() };
  vi.stubGlobal("speechSynthesis", synth);
  vi.stubGlobal("SpeechSynthesisUtterance", class { voice: unknown; text: string; constructor(text: string) { this.text = text; } });
  const { unmount } = render(<Listen message={message} open />);
  expect(screen.queryByRole("button")).toBeNull();
  unmount();
  synth.voices = [voice(false), voice(true)];
  const { rerender } = render(<Listen message={message} open />);
  fireEvent.click(screen.getByRole("button", { name: "Listen" }));
  expect(said).toHaveLength(5);
  expect(said.every((u) => (u.voice as { localService: boolean }).localService)).toBe(true);
  synth.cancel.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "Stop reading" }));
  expect(synth.cancel).toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Listen" }));
  synth.cancel.mockClear();
  rerender(<Listen message={message} open={false} />);
  expect(synth.cancel).toHaveBeenCalled(); // a closed panel is silent
});
