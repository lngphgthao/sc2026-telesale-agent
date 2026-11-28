import type { CustomerChannel } from "@/features/authentication/portal/types";
import { Icon } from "@/components/ui/icons";

/** Round channel marks: brand blue for Zalo and Facebook, jade for the hotline, the live gradient for web chat. */
export const CHANNEL_BADGE: Record<
	CustomerChannel | "Telegram",
	{ mark: React.ReactNode; tone: string }
> = {
	Telegram: { mark: "T", tone: "bg-[#0088cc]" },
	Zalo: { mark: "Z", tone: "bg-[#0068ff]" },
	Facebook: { mark: "f", tone: "bg-[#1877f2]" },
	Phone: { mark: <Icon name="phone" />, tone: "bg-[#08875f]" },
	Guest: { mark: <Icon name="chat" />, tone: "bg-[image:var(--grad)]" },
};

/** Small inline channel mark, used next to channel names. */
export function ChannelMark({
	channel,
	className = "size-[22px] text-xs",
}: {
	channel: CustomerChannel | "Telegram";
	className?: string;
}) {
	const badge = CHANNEL_BADGE[channel];
	return (
		<span
			className={`inline-grid flex-none place-items-center rounded-full font-display font-extrabold text-white [&_.ico]:size-[55%] [&_.ico]:stroke-[2.2] ${badge.tone} ${className}`}
			aria-hidden="true"
		>
			{badge.mark}
		</span>
	);
}
