// Captures mic audio in the AudioWorklet thread, downsamples to 16kHz mono,
// converts to 16-bit signed little-endian PCM, and sends compact chunks + RMS level.
class Pcm16CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetRate = 16000;
    this.chunkSamples = 1600; // 100ms at 16kHz
    this.buffer = new Int16Array(this.chunkSamples);
    this.offset = 0;
    this.resampleCarry = 0;
    this.sumSq = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0] || input[0].length === 0) {
      return true;
    }

    const channel = input[0];
    const ratio = sampleRate / this.targetRate;

    // Linear-interpolated downsampling from native rate (e.g. 48kHz) to 16kHz
    let pos = this.resampleCarry;

    while (pos < channel.length) {
      const idx = Math.floor(pos);
      const frac = pos - idx;
      const s0 = channel[idx];
      const s1 = idx + 1 < channel.length ? channel[idx + 1] : s0;
      const sample = s0 + (s1 - s0) * frac;

      const clamped = Math.max(-1, Math.min(1, sample));
      const int16 = clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
      this.buffer[this.offset++] = int16;
      this.sumSq += clamped * clamped;

      if (this.offset >= this.chunkSamples) {
        const out = this.buffer.slice(0);
        const rms = Math.sqrt(this.sumSq / this.chunkSamples);
        this.port.postMessage({ pcm: out.buffer, rms }, [out.buffer]);
        this.offset = 0;
        this.sumSq = 0;
      }

      pos += ratio;
    }

    this.resampleCarry = pos - channel.length;
    return true;
  }
}

registerProcessor('pcm16-capture-processor', Pcm16CaptureProcessor);
