"use client";

import Link from "next/link";
import type { CustomerChannel } from "@/features/portal/types";
import { useI18n } from "@/lib/i18n/provider";
import { Icon, type IconName } from "@/lib/icons";
import { ChannelMark } from "./channel-badge";
import { TELEGRAM_BOT_URL } from "./contact-links";
import { CATEGORY_SLUG, type Industry } from "./industries";
import { useOpenChat } from "./storefront-shell";

/** The three hero cards share motion and elevation; each has its own box, position and delay. */
const CARD =
	"absolute rounded-[22px] p-3.5 opacity-0 shadow-lift animate-sf-card motion-reduce:opacity-100";
const CARD_PLAIN = `${CARD} w-[min(330px,78%)] border border-edge bg-pop`;
const CARD_A = `${CARD_PLAIN} top-1.5 left-0 -rotate-2 [animation-delay:.15s]`;
const CARD_B = `${CARD_PLAIN} top-[150px] right-0 [animation-delay:.45s] max-[520px]:top-[140px]`;
const CARD_C = `${CARD} top-[300px] left-[6%] w-[min(380px,88%)] border-[1.5px] border-transparent [background:linear-gradient(var(--pop),var(--pop))_padding-box,var(--grad-pop)_border-box] [animation-delay:.8s] max-[520px]:top-[280px] max-[520px]:left-0 max-[520px]:w-full`;
const QUOTE =
	"mt-2.5 rounded-[16px_16px_16px_5px] border border-line bg-hov px-3 py-[9px] text-[13px] leading-[1.5] text-body [&_mark]:animate-sf-sweep [&_mark]:rounded-[4px] [&_mark]:px-0.5 [&_mark]:font-semibold [&_mark]:text-ink [&_mark]:[background:linear-gradient(var(--said),var(--said))_no-repeat_0_100%/0%_100%]";

const REACH: CustomerChannel[] = ["Zalo", "Facebook", "Phone"];
const INDUSTRY_TILES: Array<{ key: Industry; icon: IconName; tone: string }> = [
	{
		key: "gia-dung",
		icon: "box",
		tone: "bg-[radial-gradient(120%_90%_at_30%_20%,rgba(140,200,255,0.55),rgba(124,77,255,0.12))] text-cham-800",
	},
	{
		key: "me-be",
		icon: "spark",
		tone: "bg-[radial-gradient(120%_90%_at_30%_20%,rgba(255,170,210,0.55),rgba(255,226,150,0.25))] text-sen-ink",
	},
	{
		key: "thoi-trang",
		icon: "tag",
		tone: "bg-[radial-gradient(120%_90%_at_30%_20%,rgba(120,230,200,0.5),rgba(140,200,255,0.25))] text-ngoc-ink",
	},
];

/** Odd entries of a quote are the customer's own words, drawn under the lotus highlighter. */
function Said({ parts }: { parts: readonly string[] }) {
	return parts.map((part, index) =>
		index % 2 ? (
			<mark key={index}>{part}</mark>
		) : (
			<span key={index}>{part}</span>
		),
	);
}

export function HomeView() {
	const { t } = useI18n();
	const copy = t.storefront.home;
	const openChat = useOpenChat();

	return (
		<>
			<section className="grid items-center gap-12 pt-11 pb-16 max-[1000px]:grid-cols-1 max-[1000px]:gap-6 max-[1000px]:pt-6 min-[1001px]:grid-cols-[1.05fr_1fr]">
				<div>
					<span className="inline-flex items-center gap-2 rounded-full border border-edge bg-panel py-1 pr-3 pl-1.5 text-[12.5px] font-semibold text-body shadow-glass">
						<span className="grid size-5 place-items-center rounded-full bg-ngoc-soft">
							<span className="size-[7px] animate-pulse rounded-full bg-ngoc" />
						</span>
						{copy.live}
					</span>
					<h1 className="m-0 mt-[18px] font-display text-[clamp(38px,5.4vw,64px)] leading-[1.02] font-semibold tracking-[-0.045em] text-balance text-ink">
						{copy.headline}{" "}
						<em className="bg-[image:var(--grad-pop)] bg-clip-text pr-[0.06em] font-serif font-semibold tracking-[-0.02em] text-transparent italic">
							{copy.headlineEm}
						</em>
					</h1>
					<p className="m-0 mt-5 max-w-[50ch] text-[16.5px] leading-relaxed text-pretty text-body">
						{copy.lede}
					</p>
					<div className="mt-7 flex flex-wrap gap-2.5">
						<button
							type="button"
							className="btn primary h-12 min-w-44 justify-center rounded-[16px] px-[22px] text-[15px] max-[520px]:min-w-0 max-[520px]:flex-1"
							onClick={() => openChat({ channel: "Guest" })}
						>
							<Icon name="chat" />
							{copy.chatNow}
						</button>
						<Link
							href="/products"
							className="btn h-12 min-w-44 justify-center rounded-[16px] px-[22px] text-[15px] max-[520px]:min-w-0 max-[520px]:flex-1"
						>
							{copy.browse}
							<Icon name="arrow" />
						</Link>
					</div>
					<div className="mt-6 flex flex-wrap items-center gap-2 text-[13px] text-muted">
						<span className="max-[520px]:w-full">{copy.reachVia}</span>
						{REACH.map((channel) => (
							<button
								key={channel}
								type="button"
								className="inline-flex h-10 min-w-[124px] items-center justify-center gap-2 rounded-full border border-edge bg-hov pr-3.5 pl-2.5 text-[13px] font-semibold text-ink shadow-glass hover:bg-pop max-[520px]:min-w-0 max-[520px]:flex-1"
								onClick={() => openChat({ channel })}
							>
								<ChannelMark channel={channel} />
								{channel === "Phone" ? copy.hotline : t.channels[channel].label}
							</button>
						))}
						<a
							href={TELEGRAM_BOT_URL}
							target="_blank"
							rel="noopener noreferrer"
							aria-label={t.storefront.chat.telegram}
							className="inline-flex h-10 min-w-[124px] items-center justify-center gap-2 rounded-full border border-edge bg-hov pr-3.5 pl-2.5 text-[13px] font-semibold text-ink no-underline shadow-glass hover:bg-pop max-[520px]:min-w-0 max-[520px]:flex-1"
						>
							<ChannelMark channel="Telegram" />
							Telegram
						</a>
					</div>
				</div>

				<div
					className="relative h-[520px] max-[1000px]:mx-auto max-[1000px]:w-full max-[1000px]:max-w-[520px] max-[520px]:h-[470px]"
					role="img"
					aria-label={copy.illustrationAria}
				>
					<svg
						className="pointer-events-none absolute inset-0 size-full overflow-visible"
						viewBox="0 0 500 520"
						preserveAspectRatio="none"
						aria-hidden="true"
					>
						<path
							d="M120 120 C 60 200, 300 150, 330 240 S 120 290, 170 330"
							className="animate-sf-draw fill-none stroke-sen stroke-2 opacity-75 [stroke-dasharray:900] [stroke-dashoffset:900] [stroke-linecap:round] motion-reduce:[stroke-dashoffset:0]"
						/>
					</svg>
					<div className={CARD_A} aria-hidden="true">
						<CardHead
							channel="Zalo"
							label={t.channels.Zalo.label}
							who={copy.customer}
							time="12/10"
						/>
						<div className={`${QUOTE} [&_mark]:[animation-delay:1.1s]`}>
							<Said parts={copy.zaloText} />
						</div>
					</div>
					<div className={CARD_B} aria-hidden="true">
						<CardHead
							channel="Facebook"
							label={t.channels.Facebook.label}
							who={copy.customer}
							time="03/11"
						/>
						<div className={`${QUOTE} [&_mark]:[animation-delay:1.5s]`}>
							<Said parts={copy.fbText} />
						</div>
					</div>
					<div className={CARD_C} aria-hidden="true">
						<CardHead
							channel="Phone"
							label={copy.hotline}
							who={copy.today}
							time="09:41"
						/>
						<div className="mt-2.5 ml-[26px] rounded-[16px_16px_5px_16px] bg-[image:var(--grad)] px-3 py-[9px] text-[13px] leading-[1.5] text-white shadow-glow">
							{copy.hotlineText}
						</div>
						<div className="mt-2.5 flex flex-wrap gap-1.5">
							{copy.recall.map((item, index) => (
								<span
									key={item}
									style={{ "--i": index } as React.CSSProperties}
									className="inline-flex animate-sf-chip items-center gap-1 rounded-full bg-(--said) px-2.5 py-1 text-[11.5px] font-semibold text-sen-ink opacity-0 [animation-delay:calc(2.6s_+_var(--i)_*_0.15s)] motion-reduce:opacity-100 [&_.ico]:size-3"
								>
									<Icon name="thread" />
									{item}
								</span>
							))}
						</div>
					</div>
					<div
						className={`absolute -right-[2%] -bottom-[18px] animate-sf-memo opacity-0 [animation-delay:3.2s] motion-reduce:opacity-100 max-[520px]:hidden flex items-center gap-2.5 rounded-[16px] border border-edge bg-panel px-3.5 py-2.5 text-[12.5px] text-body shadow-glass`}
						aria-hidden="true"
					>
						<b className="font-display text-[22px] leading-none font-semibold text-ink">
							{copy.memoValue}
						</b>
						<span className="max-w-[12ch] leading-tight">{copy.memoLabel}</span>
					</div>
				</div>
			</section>

			<section className="py-10">
				<h2 className="m-0 font-display text-[clamp(26px,3vw,34px)] leading-tight font-semibold tracking-[-0.035em] text-ink">
					{copy.howTitle}
				</h2>
				<p className="m-0 mt-1.5 max-w-[56ch] text-muted">{copy.howSub}</p>
				<ol className="m-0 mt-6 grid list-none gap-4 p-0 md:grid-cols-3">
					{copy.steps.map((step, index) => (
						<li
							key={step.title}
							className="rounded-card border border-edge bg-panel p-[22px] shadow-glass"
						>
							<span className="bg-[image:var(--grad)] bg-clip-text font-display text-[44px] leading-none font-semibold tracking-[-0.04em] text-transparent tabular-nums">
								{String(index + 1).padStart(2, "0")}
							</span>
							<h3 className="m-0 mt-3 mb-1.5 font-display text-lg leading-snug font-semibold tracking-[-0.015em] text-ink">
								{step.title}
							</h3>
							<p className="m-0 text-sm text-body">{step.body}</p>
							<div className="mt-3.5 flex flex-wrap gap-1.5">
								{step.chips.map((chip) => (
									<span
										key={chip}
										className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
											index === 1
												? "bg-(--said) text-sen-ink"
												: "bg-cham-50 text-link"
										}`}
									>
										{chip}
									</span>
								))}
							</div>
						</li>
					))}
				</ol>
			</section>

			<section className="py-10" aria-labelledby="home-categories">
				<h2
					id="home-categories"
					className="m-0 font-display text-[clamp(26px,3vw,34px)] leading-tight font-semibold tracking-[-0.035em] text-ink"
				>
					{copy.catsTitle}
				</h2>
				<p className="m-0 mt-1.5 max-w-[56ch] text-muted">{copy.catsSub}</p>
				<ul className="m-0 mt-6 grid list-none gap-4 p-0 md:grid-cols-3">
					{INDUSTRY_TILES.map((item) => (
						<li key={item.key}>
							<Link
								href={`/products?category=${CATEGORY_SLUG[item.key]}`}
								className="flex items-center gap-4 rounded-card border border-edge bg-panel p-[18px] text-ink no-underline shadow-glass transition-[translate,box-shadow] duration-300 ease-out-expo hover:-translate-y-0.5 hover:shadow-lift"
							>
								<span
									className={`grid size-16 flex-none place-items-center rounded-[18px] [&_.ico]:size-[30px] [&_.ico]:stroke-[1.5] ${item.tone}`}
								>
									<Icon name={item.icon} />
								</span>
								<span className="min-w-0">
									<b className="block font-display text-[17px] font-semibold tracking-[-0.015em]">
										{t.products.industries[item.key]}
									</b>
									<small className="text-[13px] text-muted">
										{copy.cats[item.key]}
									</small>
								</span>
								<span className="ml-auto text-muted">
									<Icon name="arrow" />
								</span>
							</Link>
						</li>
					))}
				</ul>
			</section>
		</>
	);
}

function CardHead({
	channel,
	label,
	who,
	time,
}: {
	channel: CustomerChannel;
	label: string;
	who: string;
	time: string;
}) {
	return (
		<div className="flex items-center gap-2 text-xs text-muted">
			<ChannelMark channel={channel} />
			<b className="text-[12.5px] font-semibold text-ink">{label}</b>· {who}
			<time className="ml-auto tabular-nums">{time}</time>
		</div>
	);
}
