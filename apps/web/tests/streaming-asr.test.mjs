import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import { StreamingResampler } from '../src/lib/audio/resample16k.ts';

test('microphone fallback is silent; session limit notice and errors remain visible', async () => {
  const source = readFileSync(new URL('../src/features/conversations/hooks/use-streaming-asr.ts', import.meta.url), 'utf8');
  const compiled = stripTypeScriptTypes(source).replace(/^import .*;\r?$/gm, '').replace('export function useStreamingAsr', 'function useStreamingAsr');
  const hooks = { useCallback: (fn) => fn, useEffect: () => {}, useRef: (current) => ({ current }), useState: (v) => [v, () => {}] };
  const exported = new Function('useCallback', 'useEffect', 'useRef', 'useState', 'StreamingResampler', compiled+'; return { useStreamingAsr };')(hooks.useCallback, hooks.useEffect, hooks.useRef, hooks.useState, StreamingResampler);
  const previousFetch = globalThis.fetch, previousSocket = globalThis.WebSocket;
  let socket;
  class FakeSocket {
    static OPEN = 1;
    readyState = 1;
    constructor() { socket = this; }
    close() { this.readyState = 3; this.onclose?.(); }
  }
  globalThis.WebSocket = FakeSocket;
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ url: 'ws://test' }) });
  const final = [], notices = [], errors = [];
  try {
    const recorder = exported.useStreamingAsr({ onFinal: (x) => final.push(x), onNotice: (x) => notices.push(x), onError: (x) => errors.push(x) });
    await recorder.start();
    for (const reason of ['busy', 'budget', 'timeout', 'offline_error', 'empty', 'long_audio', 'model_unavailable', 'disabled']) {
      await socket.onmessage({ data: JSON.stringify({ type: 'final', text: 'kết quả', mode: 'a', fallback_reason: reason }) });
      assert.deepEqual(notices, []);assert.deepEqual(errors, []);
    }
    assert.equal(final.length, 8);final.length = 0;
    await socket.onmessage({ data: JSON.stringify({ type: 'final', text: 'kết quả', message: 'thông báo giới hạn' }) });
    assert.deepEqual(final, ['kết quả']);assert.deepEqual(notices, ['thông báo giới hạn']);assert.deepEqual(errors, []);
    await socket.onmessage({ data: JSON.stringify({ type: 'error', code: 'ASR_BUSY', message: 'hệ thống bận' }) });
    assert.deepEqual(errors, ['hệ thống bận']);assert.equal(socket.readyState, 3);
  } finally { globalThis.fetch = previousFetch;globalThis.WebSocket = previousSocket; }
});
