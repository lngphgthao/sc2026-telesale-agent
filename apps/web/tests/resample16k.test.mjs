import assert from "node:assert/strict";
import test from "node:test";
import { StreamingResampler } from "../src/lib/audio/resample16k.ts";

function wave(rate, frequency) {
  return Float32Array.from({ length: rate }, (_, i) => Math.sin(2 * Math.PI * frequency * i / rate));
}

function convert(input, rate, sizes) {
  const resampler = new StreamingResampler(rate);
  const parts = [];
  let offset = 0;
  let part = 0;
  while (offset < input.length) {
    const end = Math.min(input.length, offset + sizes[part++ % sizes.length]);
    parts.push(resampler.push(input.subarray(offset, end)));
    offset = end;
  }
  parts.push(resampler.finish());
  const result = new Float32Array(parts.reduce((sum, p) => sum + p.length, 0));
  let at = 0;
  for (const p of parts) { result.set(p, at); at += p.length; }
  return result;
}

for (const rate of [16000, 44100, 48000]) {
  test(`${rate} Hz: preserves duration and sample continuity across chunks`, () => {
    const input = wave(rate, 440);
    const whole = convert(input, rate, [rate]);
    const chunks = convert(input, rate, [1, 4096, 71, 953]);
    assert.equal(chunks.length, 16000);
    assert.deepEqual(chunks, whole);
    const error = chunks.slice(100, -100).reduce((sum, x, i) =>
      sum + Math.abs(x - Math.sin(2 * Math.PI * 440 * (i + 100) / 16000)), 0) / 15800;
    assert.ok(error < 0.02, `mean error ${error}`);
  });
}

test("suppresses audio above the output Nyquist limit", () => {
  const rms = (data) => Math.sqrt(data.slice(100, -100).reduce((sum, x) => sum + x * x, 0) / (data.length - 200));
  assert.ok(rms(convert(wave(48000, 12000), 48000, [4096])) <
    0.1 * rms(convert(wave(48000, 1000), 48000, [4096])));
});
