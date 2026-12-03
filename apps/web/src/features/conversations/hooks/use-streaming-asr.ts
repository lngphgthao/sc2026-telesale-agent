"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { StreamingResampler } from "@/lib/audio/resample16k";

type Phase = "idle" | "connecting" | "recording" | "finishing";
type Events = { onFinal: (text: string) => void; onError: (message: string) => void; onNotice?: (message: string) => void };

export function useStreamingAsr({ onFinal, onError, onNotice }: Events) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [partial, setPartial] = useState("");
  const socketRef = useRef<WebSocket | null>(null);
  const micRef = useRef<MediaStream | null>(null);
  const contextRef = useRef<AudioContext | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const resamplerRef = useRef<StreamingResampler | null>(null);
  const phaseRef = useRef<Phase>("idle");
  const requestRef = useRef(0);
  const callbacksRef = useRef({ onFinal, onError, onNotice });
  callbacksRef.current = { onFinal, onError, onNotice };

  const setCurrentPhase = (next: Phase) => {
    phaseRef.current = next;
    setPhase(next);
  };

  const releaseMic = useCallback(() => {
    processorRef.current?.disconnect();
    sourceRef.current?.disconnect();
    processorRef.current = null;
    sourceRef.current = null;
    resamplerRef.current = null;
    micRef.current?.getTracks().forEach((track) => track.stop());
    micRef.current = null;
    void contextRef.current?.close();
    contextRef.current = null;
  }, []);

  const stop = useCallback(() => {
    if (phaseRef.current !== "recording") return;
    const tail = resamplerRef.current?.finish();
    const socket = socketRef.current;
    releaseMic();
    setCurrentPhase("finishing");
    if (socket?.readyState === WebSocket.OPEN) {
      if (tail?.length) socket.send(tail.buffer as ArrayBuffer);
      socket.send("stop");
    }
  }, [releaseMic]);

  const cancel = useCallback(() => {
    requestRef.current += 1;
    const socket = socketRef.current;
    socketRef.current = null;
    socket?.close();
    releaseMic();
    setPartial("");
    setCurrentPhase("idle");
  }, [releaseMic]);

  const start = useCallback(async () => {
    if (phaseRef.current !== "idle") return;
    const request = ++requestRef.current;
    setCurrentPhase("connecting");
    setPartial("");
    try {
      const response = await fetch("/api/transcriptions/stream-ticket", { method: "POST" });
      if (request !== requestRef.current) return;
      if (!response.ok) throw new Error("Không mở được kết nối ASR trực tiếp.");
      const { url } = (await response.json()) as { url: string };
      const socket = new WebSocket(url);
      socketRef.current = socket;
      socket.onmessage = async (event: MessageEvent<string>) => {
        if (socketRef.current !== socket) return;
        const message = JSON.parse(event.data) as { type: string; text?: string; message?: string };
        if (message.type === "ready") {
          try {
            const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
            if (socketRef.current !== socket || socket.readyState !== WebSocket.OPEN) {
              mic.getTracks().forEach((track) => track.stop());
              return;
            }
            micRef.current = mic;
            const context = new AudioContext();
            contextRef.current = context;
            const source = context.createMediaStreamSource(mic);
            const processor = context.createScriptProcessor(4096, 1, 1);
            const resampler = new StreamingResampler(context.sampleRate);
            sourceRef.current = source;
            processorRef.current = processor;
            resamplerRef.current = resampler;
            processor.onaudioprocess = (audioEvent) => {
              if (socket.readyState !== WebSocket.OPEN || phaseRef.current !== "recording") return;
              const input = audioEvent.inputBuffer.getChannelData(0);
              const output = resampler.push(input);
              if (output.length) socket.send(output.buffer as ArrayBuffer);
            };
            source.connect(processor);
            processor.connect(context.destination);
            await context.resume();
            setCurrentPhase("recording");
          } catch {
            callbacksRef.current.onError("Không truy cập được micro. Hãy kiểm tra quyền micro.");
            socket.close();
          }
        } else if (message.type === "partial") {
          setPartial(message.text || "");
        } else if (message.type === "final") {
          releaseMic();
          setPartial("");
          setCurrentPhase("idle");
          if (message.message) callbacksRef.current.onNotice?.(message.message);
          if (message.text?.trim()) callbacksRef.current.onFinal(message.text.trim());
          else callbacksRef.current.onError("Không nhận dạng được giọng nói.");
        } else if (message.type === "error") {
          callbacksRef.current.onError(message.message || "ASR trực tiếp gặp lỗi.");
          socket.close();
        }
      };
      socket.onerror = () => callbacksRef.current.onError("Mất kết nối ASR trực tiếp.");
      socket.onclose = () => {
        if (socketRef.current !== socket) return;
        if (socketRef.current === socket) socketRef.current = null;
        releaseMic();
        setCurrentPhase("idle");
      };
    } catch (error) {
      if (request !== requestRef.current) return;
      releaseMic();
      setCurrentPhase("idle");
      callbacksRef.current.onError(error instanceof Error ? error.message : "Không mở được ASR trực tiếp.");
    }
  }, [releaseMic]);

  useEffect(() => cancel, [cancel]);

  return { phase, partial, start, stop, cancel };
}
