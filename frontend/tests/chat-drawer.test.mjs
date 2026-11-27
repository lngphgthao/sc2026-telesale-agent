import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import vm from "node:vm";
import { TELEGRAM_BOT_URL } from "../src/features/storefront/contact-links.ts";

const require = createRequire(import.meta.url);
const { loadBindings, transform } = require("next/dist/build/swc");
await loadBindings();
const { code: source } = await transform(readFileSync(new URL("../src/features/storefront/chat-drawer.tsx", import.meta.url), "utf8"), {
	filename: "chat-drawer.tsx",
	jsc: { parser: { syntax: "typescript", tsx: true }, transform: { react: { runtime: "automatic" } } },
	module: { type: "commonjs" },
});

// Run the real drawer's hook transitions without a DOM or chat/backend connection.
function drawer(savedSession, request, runtime = {}) {
	const slots = [];
	let cursor = 0;
	let changed = false;
	let effects = [];
	const useState = (initial) => {
		const index = cursor++;
		if (!(index in slots)) slots[index] = typeof initial === "function" ? initial() : initial;
		return [slots[index], (next) => {
			const value = typeof next === "function" ? next(slots[index]) : next;
			changed ||= !Object.is(slots[index], value);
			slots[index] = value;
		}];
	};
	const modules = {
		"react/jsx-runtime": require("react/jsx-runtime"),
		react: {
			useState,
			useMemo: (factory) => factory(),
			useRef: (current) => useState({ current })[0],
			useEffect: (effect, deps) => {
				const index = cursor++;
				if (!slots[index] || deps.some((dep, i) => !Object.is(dep, slots[index][i]))) {
					effects.push(effect);
					slots[index] = deps;
				}
			},
		},
		"@/features/portal/session": {
			loadCustomerSession: () => savedSession,
			saveCustomerSession: (session) => { savedSession = session; },
		},
		"@/features/portal/channels": {
			chatScope: (session) => `${session.channel}:${session.identity}`,
			chatChannel: (channel) => channel,
			chatIdentity: (session) => ({ phone: session.identity }),
			chatMetadata: () => ({}),
		},
		"@/hooks/use-chat-stream": { useChatStream: () => runtime.chat },
		"@/hooks/use-streaming-asr": { useStreamingAsr: (events) => {
			runtime.asrEvents = events;
			return runtime.recorder;
		} },
		"@/features/customer/components/conversation-pane": { MicButton: function MicButton() {} },
		"@/features/customer/components/advice-panel": { useCatalog: () => [] },
		"./contact-links": { TELEGRAM_BOT_URL },
		"@/lib/i18n/provider": { useI18n: () => ({ t: {
			storefront: { chat: { suggestions: [] } },
			customer: { hearing: (text) => `Hearing: ${text}` },
			channels: Object.fromEntries(["Guest", "Zalo", "Facebook", "Phone"].map((channel) => [channel, { label: channel }])),
		} }) },
	};
	const exports = {};
	vm.runInNewContext(source, {
		exports,
		require: (name) => modules[name] ?? {},
		window: { setTimeout: () => 0, clearTimeout() {}, addEventListener() {}, removeEventListener() {} },
	});
	const props = { open: true, request, onMinimize() {}, onReply() {}, onSessionChange() {} };
	const render = () => {
		for (let attempt = 0; attempt < 10; attempt++) {
			cursor = 0;
			changed = false;
			effects = [];
			const tree = exports.ChatDrawer(props);
			for (const effect of effects) effect();
			if (!changed) return tree.props.children[1];
		}
		throw new Error("Drawer state did not settle");
	};
	return {
		render,
		intro: () => {
			const entry = render();
			cursor = slots.length;
			return entry.type(entry.props);
		},
		stage: () => {
			const stage = render();
			cursor = slots.length;
			effects = [];
			const tree = stage.type({ ...stage.props, open: runtime.open ?? true });
			for (const effect of effects) effect();
			return tree;
		},
		mount: (element) => {
			cursor = slots.length;
			effects = [];
			const tree = element.type(element.props);
			for (const effect of effects) effect();
			return tree;
		},
		request: (next) => { props.request = next; return render(); },
		saved: () => savedSession,
	};
}

const guest = { name: "Khách", channel: "Guest", identity: "guest-123" };

for (const channel of ["Zalo", "Facebook", "Phone", "Guest"]) {
	test(`${channel}: saved web chat cannot bypass entry on mount or later clicks`, () => {
		const first = drawer(guest, { channel, nonce: 1 });
		assert.equal(first.render().type.name, "IntroStage");
		assert.equal(first.render().props.channel, channel);
		assert.equal(first.saved(), guest);

		const active = drawer(guest, { nonce: 1 });
		assert.equal(active.render().type.name, "ChatStage");
		const entry = active.request({ channel, nonce: 2 });
		assert.equal(entry.type.name, "IntroStage");
		assert.equal(entry.props.channel, channel);
		const next = { name: "Khách", channel, identity: "account-456" };
		entry.props.onStart(next);
		assert.equal(active.render().type.name, "ChatStage");
		assert.equal(active.render().props.session, next);
		assert.equal(active.request({ nonce: 3 }).props.session, next);
	});
}

test("switching entry channels or clicking again resets the identity form", () => {
	const chat = drawer(null, { channel: "Zalo", nonce: 1 });
	const firstKey = chat.render().key;
	assert.notEqual(chat.request({ channel: "Phone", nonce: 2 }).key, firstKey);
	assert.notEqual(chat.request({ channel: "Zalo", nonce: 3 }).key, firstKey);
});

function elements(tree) {
	if (!tree || typeof tree !== "object") return [];
	return [tree, ...[tree.props?.children].flat(Infinity).flatMap(elements)];
}

test("Phone uses the shared recorder and sends ASR input; other channels keep text input", () => {
	for (const channel of ["Phone", "Guest", "Zalo", "Facebook"]) {
		const sent = [];
		let cancelled = 0;
		const runtime = {
			chat: { messages: [], sessionStatus: "active", sessionInitialized: true, loading: false, sendMessage: (...args) => sent.push(args) },
			recorder: { phase: "idle", partial: "hello", cancel: () => cancelled++, start() {}, stop() {} },
		};
		const chat = drawer({ ...guest, channel }, { nonce: 1 }, runtime);
		const nodes = elements(chat.stage());
		const phone = nodes.find((node) => node.type?.name === "PhoneComposer");
		assert.equal(Boolean(phone), channel === "Phone");
		assert.equal(nodes.some((node) => node.props?.id === "storefront-composer"), channel !== "Phone");
		if (phone) {
			const controls = elements(chat.mount(phone));
			assert.ok(controls.some((node) => node.type?.name === "MicButton" && !node.props.disabled));
			assert.ok(controls.some((node) => node.props?.role === "status"));
			runtime.asrEvents.onFinal("  hello  ");
			assert.equal(sent[0][0], "hello");
			assert.equal(sent[0][2], "asr_transcript");
			assert.equal(cancelled, 0);
			chat.mount({ ...phone, props: { ...phone.props, active: false } });
			assert.equal(cancelled, 1);
			runtime.asrEvents.onFinal("late transcript");
			assert.equal(sent.length, 1);
		}
	}
});

test("Phone recording is disabled while hidden, waiting for a session, or awaiting a reply", () => {
	for (const state of [{ open: false }, { sessionInitialized: false }, { loading: true }, { sessionStatus: "ended" }]) {
		const runtime = { ...state, chat: { messages: [], sessionStatus: "active", sessionInitialized: true, loading: false, ...state } };
		const chat = drawer({ ...guest, channel: "Phone" }, { nonce: 1 }, runtime);
		const phone = elements(chat.stage()).find((node) => node.type?.name === "PhoneComposer");
		assert.equal(phone.props.active, false);
	}
});

test("Web chat options keep Guest selected and exclude Telegram", () => {
	const entry = drawer(guest, { channel: "Guest", nonce: 1 });
	const nodes = elements(entry.intro());
	const telegram = nodes.find((node) => node.type === "a" && node.props.href === TELEGRAM_BOT_URL);
	assert.equal(telegram, undefined);
	const options = nodes.filter((node) => node.type === "button" && "aria-pressed" in node.props);
	assert.equal(options.length, 4);
	assert.equal(options[0].props["aria-pressed"], true);
});

test("dock uses equal circles, shows Web chat hover label, and selects Guest on click", async () => {
	const { code } = await transform(readFileSync(new URL("../src/features/storefront/storefront-shell.tsx", import.meta.url), "utf8") + "\nexport { ContactDock };", {
		filename: "storefront-shell.tsx",
		jsc: { parser: { syntax: "typescript", tsx: true }, transform: { react: { runtime: "automatic" } } },
		module: { type: "commonjs" },
	});
	const exports = {};
	let pathname = "/";
	const messages = { storefront: { dock: { Zalo: "Zalo", Facebook: "Facebook", Phone: "Phone", Telegram: "Telegram" }, chat: { web: "Web chat", telegram: "Open Telegram" } } };
	vm.runInNewContext(code, {
		exports,
		require: (name) => ({
			"react/jsx-runtime": require("react/jsx-runtime"),
			react: { createContext: () => ({}) },
			"next/dynamic": () => null,
			"next/navigation": { usePathname: () => pathname },
			"@/lib/i18n/provider": { useI18n: () => ({ t: messages }) },
			"./channel-badge": { CHANNEL_BADGE: Object.fromEntries(["Guest", "Zalo", "Facebook", "Phone", "Telegram"].map((c) => [c, { mark: c, tone: "" }])) },
			"./contact-links": { TELEGRAM_BOT_URL },
		}[name] ?? {}),
	});
	let selected;
	const nodes = elements(exports.ContactDock({ hidden: false, unread: 0, onOpen: (next) => { selected = next; } }));
	const web = nodes.find((node) => node.type === "button" && node.props["aria-label"] === "Web chat");
	assert.ok(web);
	web.props.onClick();
	assert.equal(selected.channel, "Guest");
	const circles = nodes.filter((node) => node.type === "span" && node.props["aria-hidden"] === "true");
	assert.equal(circles.length, 5);
	assert.ok(circles.every((node) => node.props.className.includes("size-12")));
	assert.ok(elements(web).some((node) => node.props?.children === "Web chat" && node.props.className.includes("group-hover/contact:opacity-100")));
	assert.ok(nodes.some((node) => node.type === "a" && node.props.href === TELEGRAM_BOT_URL && node.props.target === "_blank"));
	pathname = "/products/SKU-SN-RUN1";
	const productNodes = elements(exports.ContactDock({ hidden: false, unread: 0, onOpen() {} }));
	assert.ok(!productNodes.some((node) => node.type === "a" && node.props.href === TELEGRAM_BOT_URL));
});
