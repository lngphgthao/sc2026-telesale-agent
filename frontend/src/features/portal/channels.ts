import type { Channel, Identity } from "@/types/api";
import type { CustomerChannel, CustomerSession } from "./types";

export type LoginChannel = {
	id: CustomerChannel;
	label: string;
	mark: string;
	identityLabel: string;
	identityPlaceholder: string;
	inputType: "text" | "tel";
	autoComplete: string;
};

export const LOGIN_CHANNELS: LoginChannel[] = [
	{
		id: "Facebook",
		label: "Facebook",
		mark: "f",
		identityLabel: "Facebook ID",
		identityPlaceholder: "Nhập Facebook ID của bạn",
		inputType: "text",
		autoComplete: "off",
	},
	{
		id: "Zalo",
		label: "Zalo",
		mark: "Z",
		identityLabel: "Zalo ID",
		identityPlaceholder: "Nhập Zalo ID của bạn",
		inputType: "text",
		autoComplete: "off",
	},
	{
		id: "Phone",
		label: "Số điện thoại",
		mark: "☎",
		identityLabel: "Số điện thoại",
		identityPlaceholder: "Nhập số điện thoại của bạn",
		inputType: "tel",
		autoComplete: "tel",
	},
];

/** Copy per channel; visuals come from ``.customer-platform[data-channel]`` in aurora.css. */
export type ChannelExperience = {
	platformName: string;
	platformSubtitle: string;
	shopName: string;
	shopSubtitle: string;
	welcomeText: string;
	composerPlaceholder: string;
};

export const CHANNEL_EXPERIENCE: Record<CustomerChannel, ChannelExperience> = {
	Facebook: {
		platformName: "Sudo Home · Facebook",
		platformSubtitle: "Nhắn tin trực tiếp với shop",
		shopName: "Sudo Home",
		shopSubtitle: "Đang hoạt động · Trả lời nhanh",
		welcomeText: "Bạn đang nhắn tin trực tiếp với Sudo Home trên Facebook.",
		composerPlaceholder: "Nhắn tin cho shop…",
	},
	Zalo: {
		platformName: "Sudo Home · Zalo OA",
		platformSubtitle: "Zalo OA · Sudo Home",
		shopName: "Sudo Home · Official Account",
		shopSubtitle: "Tài khoản chính thức · Đang hoạt động",
		welcomeText: "Bạn đang trò chuyện với Zalo Official Account của Sudo Home.",
		composerPlaceholder: "Nhắn tin tới Zalo OA…",
	},
	Phone: {
		platformName: "Sudo Home · Điện thoại",
		platformSubtitle: "Cuộc gọi tư vấn · Trợ lý thoại",
		shopName: "Sudo Home",
		shopSubtitle: "Đang hoạt động · Trợ lý AI",
		welcomeText: "Gọi cho trợ lý Sudo Home: nói qua micro, tải file ghi âm hoặc gõ lời thoại.",
		composerPlaceholder: "Nhập lời thoại…",
	},
};

export function chatChannel(channel: CustomerChannel): Channel {
	if (channel === "Phone") return "hotline";
	if (channel === "Zalo") return "zalo_oa";
	return "chat_fanpage";
}

export function chatIdentity(session: CustomerSession): Identity {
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
