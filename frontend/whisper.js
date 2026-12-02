/* AgroTwin: Whisper speech recognition in the visitor's own browser.
 * Same model the laptop install runs (OpenAI Whisper "small", int8), exported to ONNX by Hugging Face
 * (onnx-community/whisper-small) and run with transformers.js on WebGPU when available, otherwise WebAssembly.
 * Used only when the browser has no built-in recogniser and the server has no local Whisper (the cloud deployment).
 * The model (~250 MB) downloads once and stays in the browser cache; audio never leaves the device. */
const BrowserWhisper = (() => {
  const LIB = "https://cdn.jsdelivr.net/npm/@huggingface/transformers@4.3.2";
  const MODEL = "onnx-community/whisper-small";
  let asr = null;

  async function load(onProgress) {
    if (asr) return asr;
    const { pipeline, env } = await import(LIB);
    env.allowLocalModels = false;
    const files = {};
    const progress = (p) => {
      if (!onProgress || !p.file) return;
      if (p.total) files[p.file] = [p.loaded || 0, p.total];
      const got = Object.values(files).reduce((a, [l]) => a + l, 0), all = Object.values(files).reduce((a, [, t]) => a + t, 0);
      if (all) onProgress(Math.min(99, Math.round((100 * got) / all)));
    };
    const opts = { dtype: { encoder_model: "q8", decoder_model_merged: "q8" }, progress_callback: progress };
    try {
      if (!navigator.gpu) throw new Error("no WebGPU");
      asr = await pipeline("automatic-speech-recognition", MODEL, { ...opts, device: "webgpu" });
    } catch {
      asr = await pipeline("automatic-speech-recognition", MODEL, { ...opts, device: "wasm" });
    }
    return asr;
  }

  async function toPcm16k(blob) {
    const buf = await blob.arrayBuffer();
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const ctx = new Ctx({ sampleRate: 16000 });
    try {
      const audio = await ctx.decodeAudioData(buf);
      if (audio.numberOfChannels === 1) return audio.getChannelData(0);
      const a = audio.getChannelData(0), b = audio.getChannelData(1), out = new Float32Array(a.length);
      for (let i = 0; i < a.length; i++) out[i] = (a[i] + b[i]) / 2;
      return out;
    } finally { ctx.close(); }
  }

  /** blob: recorded audio; lang: "ar" | "en". Returns the transcript text. */
  async function transcribe(blob, lang, onProgress) {
    const pipe = await load(onProgress);
    const pcm = await toPcm16k(blob);
    const out = await pipe(pcm, { language: lang === "ar" ? "arabic" : "english", task: "transcribe", chunk_length_s: 30 });
    return (out.text || "").trim();
  }

  return { transcribe, load, model: MODEL };
})();
window.BrowserWhisper = BrowserWhisper;
