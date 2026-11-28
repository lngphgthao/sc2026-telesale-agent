/** Band-limited, stateful conversion of microphone PCM to 16 kHz. */
const OUTPUT_RATE = 16000;
const RADIUS = 24;
const PHASES = 256;

export class StreamingResampler {
  private readonly ratio: number;
  private readonly kernels: Float32Array[];
  private samples = new Float32Array(0);
  private baseIndex = 0;
  private inputCount = 0;
  private outputCount = 0;
  private finished = false;

  constructor(inputRate: number) {
    if (!Number.isFinite(inputRate) || inputRate < OUTPUT_RATE) {
      throw new Error("Microphone sample rate must be at least 16 kHz");
    }
    this.ratio = inputRate / OUTPUT_RATE;
    const cutoff = 0.47 / this.ratio;
    this.kernels = this.ratio === 1 ? [] : Array.from({ length: PHASES + 1 }, (_, phase) => {
      const kernel = new Float32Array(RADIUS * 2);
      const fraction = phase / PHASES;
      let sum = 0;
      for (let tap = 0; tap < kernel.length; tap++) {
        const distance = tap - RADIUS + 1 - fraction;
        const x = 2 * cutoff * distance;
        const sinc = Math.abs(x) < 1e-8 ? 1 : Math.sin(Math.PI * x) / (Math.PI * x);
        const window = 0.5 + 0.5 * Math.cos(Math.PI * distance / RADIUS);
        kernel[tap] = 2 * cutoff * sinc * window;
        sum += kernel[tap];
      }
      for (let tap = 0; tap < kernel.length; tap++) kernel[tap] /= sum;
      return kernel;
    });
  }

  push(chunk: Float32Array): Float32Array {
    if (this.finished) throw new Error("Resampler already finished");
    if (this.ratio === 1) {
      this.inputCount += chunk.length;
      return chunk;
    }
    const joined = new Float32Array(this.samples.length + chunk.length);
    joined.set(this.samples);
    joined.set(chunk, this.samples.length);
    this.samples = joined;
    this.inputCount += chunk.length;
    return this.drain(false);
  }

  finish(): Float32Array {
    if (this.finished) return new Float32Array(0);
    this.finished = true;
    if (this.ratio === 1) return new Float32Array(0);
    const tail = this.drain(true);
    this.samples = new Float32Array(0);
    return tail;
  }

  private drain(flush: boolean): Float32Array {
    const output: number[] = [];
    while (flush
      ? this.outputCount < Math.round(this.inputCount / this.ratio)
      : Math.floor(this.outputCount * this.ratio) + RADIUS < this.inputCount) {
      const position = this.outputCount * this.ratio;
      const center = Math.floor(position);
      const phase = Math.round((position - center) * PHASES);
      const kernel = this.kernels[phase];
      let value = 0;
      for (let tap = 0; tap < kernel.length; tap++) {
        const index = center + tap - RADIUS + 1;
        if (index >= this.baseIndex && index < this.inputCount) {
          value += this.samples[index - this.baseIndex] * kernel[tap];
        }
      }
      output.push(value);
      this.outputCount++;
    }
    const keepFrom = Math.min(this.inputCount,
      Math.max(this.baseIndex, Math.floor(this.outputCount * this.ratio) - RADIUS + 1));
    if (keepFrom > this.baseIndex) {
      this.samples = this.samples.slice(keepFrom - this.baseIndex);
      this.baseIndex = keepFrom;
    }
    return Float32Array.from(output);
  }
}
