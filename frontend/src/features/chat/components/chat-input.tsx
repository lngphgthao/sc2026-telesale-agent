"use client";

import { useRef, useState, type ChangeEvent, type KeyboardEvent } from "react";
import { Send, Paperclip, Mic, Square } from "lucide-react";

interface ChatInputProps {
  onSend: (text: string) => void;
  onAudio?: (audio: Blob, filename: string) => void;
  loading?: boolean;
  transcribing?: boolean;
}

export function ChatInput({ onSend, onAudio, loading, transcribing }: ChatInputProps) {
  const [value, setValue] = useState("");
  const [recording, setRecording] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const busy = loading || transcribing;

  const submit = () => {
    const text = value.trim();
    if (!text || busy) return;
    onSend(text);
    setValue("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  const onInput = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  };

  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file && onAudio) onAudio(file, file.name);
  };

  const toggleRecording = async () => {
    if (recording) {
      recorderRef.current?.stop();
      return;
    }
    if (!onAudio || !navigator.mediaDevices?.getUserMedia) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      recorder.ondataavailable = (event) => chunks.push(event.data);
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        setRecording(false);
        const audio = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
        if (audio.size > 0) onAudio(audio, "recording.webm");
      };
      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch (error) {
      console.error("Microphone unavailable:", error);
      setRecording(false);
    }
  };

  return (
    <div className="relative z-20 flex w-full shrink-0 justify-center px-4 pb-4 pt-2">
      <div className="flex w-full max-w-2xl items-end gap-2 rounded-full border border-white/70 bg-[rgba(255,255,255,0.78)] px-2 py-1.5 shadow-float backdrop-blur-2xl">
        <input
          ref={fileRef}
          type="file"
          accept=".wav,.mp3,.m4a,.webm,audio/*"
          className="hidden"
          onChange={onFile}
        />
        <button
          type="button"
          onClick={() => fileRef.current?.click()}
          className="mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[var(--text-muted)] transition hover:bg-[var(--bg-cream)] hover:text-[var(--text-primary)]"
          title="Tải file ghi âm"
          aria-label="Tải file ghi âm"
          disabled={busy || recording}
        >
          <Paperclip className="h-4 w-4" strokeWidth={1.75} />
        </button>

        <textarea
          ref={textareaRef}
          rows={1}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={onKeyDown}
          onInput={onInput}
          disabled={busy}
          placeholder={transcribing ? "Đang nhận dạng giọng nói…" : "Hỏi về sản phẩm, giá, tồn kho…"}
          className="max-h-[140px] min-h-[36px] flex-1 resize-none bg-transparent py-2 text-[13.5px] leading-snug text-[var(--text-primary)] outline-none placeholder:text-[var(--text-muted)] disabled:opacity-60"
        />

        <button
          type="button"
          onClick={toggleRecording}
          className={`mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full transition hover:bg-[var(--bg-cream)] ${
            recording ? "text-red-600" : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          }`}
          title={recording ? "Dừng ghi âm" : "Ghi âm"}
          aria-label={recording ? "Dừng ghi âm" : "Ghi âm"}
          aria-pressed={recording}
          disabled={busy && !recording}
        >
          {recording ? <Square className="h-4 w-4" /> : <Mic className="h-4 w-4" strokeWidth={1.75} />}
        </button>

        <button
          type="button"
          onClick={submit}
          disabled={busy || !value.trim()}
          className="mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[var(--accent-caramel)] text-white transition hover:bg-[var(--accent-gold)] disabled:opacity-40 disabled:hover:bg-[var(--accent-caramel)]"
          title="Gửi"
          aria-label="Gửi"
        >
          <Send className="h-4 w-4" strokeWidth={2} />
        </button>
      </div>
    </div>
  );
}
