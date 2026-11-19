import type { Channel, Identity } from "@/types/api";
import type { CustomerChannel, CustomerSession } from "./types";

/** Cấu hình kỹ thuật của từng kênh; nhãn và lời hiển thị nằm trong ``t.channels[id]``. */
export type LoginChannel = {
	id: Exclude<CustomerChannel, "Guest">;
	mark: string;
	inputType: "text" | "tel";
	autoComplete: string;
};

export const LOGIN_CHANNELS: LoginChannel[] = [
	{ id: "Facebook", mark: "f", inputType: "text", autoComplete: "off" },
	{ id: "Zalo", mark: "Z", inputType: "text", autoComplete: "off" },
	{ id: "Phone", mark: "☎", inputType: "tel", autoComplete: "tel" },
];

export function chatChannel(channel: CustomerChannel): Channel {
	if (channel === "Phone") return "hotline";
	if (channel === "Zalo") return "zalo_oa";
	if (channel === "Guest") return "web_chat";
	return "chat_fanpage";
}

export function chatIdentity(session: CustomerSession): Identity {
	if (session.channel === "Guest") return {};
	if (session.channel === "Phone") return { phone: session.identity };
	if (session.channel === "Zalo") return { zalo_id: session.identity };
	return { fb_id: session.identity };
}

export function chatMetadata(session: CustomerSession) {
	return { name: session.name, ...chatIdentity(session) } as Record<string, string>;
}

export function chatScope(session: CustomerSession) {
	let hash = 5381;
	const value = `${session.channel}:${session.identity}`;
	for (let index = 0; index < value.length; index += 1) {
		hash = (hash << 5) + hash + value.charCodeAt(index);
	}
	return `${session.channel}:${(hash >>> 0).toString(36)}`;
}
