"use client";

import { useState, type FormEvent } from "react";
import { PhoneCall } from "lucide-react";
import type { Channel, Identity } from "@/types/api";

const CHANNELS: Array<{ value: Channel; label: string; field: keyof Identity; placeholder: string }> = [
  { value: "hotline", label: "Hotline", field: "phone", placeholder: "Số điện thoại gọi đến" },
  { value: "zalo_oa", label: "Zalo OA", field: "zalo_id", placeholder: "Zalo ID" },
  { value: "chat_fanpage", label: "Fanpage", field: "fb_id", placeholder: "Facebook ID" },
  { value: "web_chat", label: "Web chat", field: "phone", placeholder: "SĐT (không bắt buộc)" },
];

interface SessionStartProps {
  onStart: (channel: Channel, identity: Identity | null) => Promise<unknown>;
  error?: string;
}

export function SessionStart({ onStart, error }: SessionStartProps) {
  const [channel, setChannel] = useState<Channel>("hotline");
  const [value, setValue] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const config = CHANNELS.find((item) => item.value === channel) ?? CHANNELS[0];

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    const trimmed = value.trim();
    await onStart(channel, trimmed ? { [config.field]: trimmed } : null);
    setSubmitting(false);
  };

  return (
    <form
      onSubmit={submit}
      className="mx-auto mt-3 flex w-full max-w-3xl flex-wrap items-center gap-2 rounded-2xl bg-white/80 px-4 py-3 text-[12.5px] shadow"
      aria-label="Bắt đầu cuộc gọi"
    >
      <PhoneCall className="h-4 w-4 text-[var(--accent-caramel)]" aria-hidden="true" />
      <label className="sr-only" htmlFor="session-channel">Kênh</label>
      <select
        id="session-channel"
        value={channel}
        onChange={(e) => setChannel(e.target.value as Channel)}
        className="rounded-lg border border-black/10 bg-white px-2 py-1.5"
      >
        {CHANNELS.map((item) => (
          <option key={item.value} value={item.value}>{item.label}</option>
        ))}
      </select>
      <label className="sr-only" htmlFor="session-identity">{config.placeholder}</label>
      <input
        id="session-identity"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder={config.placeholder}
        inputMode={config.field === "phone" ? "tel" : "text"}
        className="min-w-[180px] flex-1 rounded-lg border border-black/10 bg-white px-2 py-1.5"
      />
      <button
        type="submit"
        disabled={submitting}
        className="rounded-full bg-[var(--accent-caramel)] px-3 py-1.5 font-medium text-white disabled:opacity-50"
      >
        {submitting ? "Đang nhận diện..." : "Bắt đầu phiên"}
      </button>
      {error && <p role="alert" className="w-full text-red-600">{error}</p>}
    </form>
  );
}
