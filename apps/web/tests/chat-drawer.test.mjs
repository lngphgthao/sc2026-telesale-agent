import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import vm from "node:vm";
import { TELEGRAM_BOT_URL } from "../src/features/storefront/contact-links.ts";
import { advisedByReply } from "../src/features/conversations/customer/components/advised-match.ts";

const require = createRequire(import.meta.url);
const { loadBindings, transform } = require("next/dist/build/swc");
await loadBindings();
const types = await import("../src/features/authentication/portal/types.ts");
const { code: sessionSource } = await transform(readFileSync(new URL("../src/features/authentication/portal/session.ts", import.meta.url), "utf8"), {
	filename: "session.ts", jsc: { parser: { syntax: "typescript" } }, module: { type: "commonjs" },
});
const portalSession = {};
vm.runInNewContext(sessionSource, { exports: portalSession, require: () => types });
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
	let intro;
	let introCursor;
	const introCleanups = [];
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
		"@/features/authentication/portal/session": {
			validateCustomerLogin: portalSession.validateCustomerLogin,
			checkKnownCustomer: runtime.lookup ?? (async () => "found"),
			loadCustomerSession: () => savedSession,
			saveCustomerSession: (session) => { savedSession = session; },
		},
		"@/features/authentication/portal/channels": {
			chatScope: (session) => `${session.channel}:${session.identity}`,
			chatChannel: (channel) => channel,
			chatIdentity: (session) => ({ phone: session.identity }),
			chatMetadata: () => ({}),
		},
		"@/features/conversations/hooks/use-chat-stream": { useChatStream: () => runtime.chat },
		"@/features/conversations/hooks/use-streaming-asr": { useStreamingAsr: (events) => {
			runtime.asrEvents = events;
			return runtime.recorder;
		} },
		"@/features/conversations/customer/components/conversation-pane": { ConversationPane: function ConversationPane() {} },
		"@/features/conversations/customer/types": { formatTurnTime: () => "12:00" },
		"@/features/conversations/customer/components/advice-panel": { useCatalog: () => [] },
		"@/features/conversations/customer/components/advised-match": { advisedByReply },
		"./contact-links": { TELEGRAM_BOT_URL },
		"@/lib/i18n/provider": { useI18n: () => ({ t: {
			storefront: { chat: { suggestions: [], startVia: (channel) => channel } },
			customer: { hearing: (text) => `Hearing: ${text}` },
			login: { name: "Name", namePlaceholder: "Your name", checking: "Checking", errors: { channel: "channel", missing: "missing", phone: "phone", unknown: "unknown", unavailable: "unavailable" } },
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
			if (!intro) { intro = render(); introCursor = slots.length; }
			cursor = introCursor;
			effects = [];
			const tree = intro.type(intro.props);
			for (const effect of effects) {
				const cleanup = effect();
				if (typeof cleanup === "function") introCleanups.push(cleanup);
			}
			return tree;
		},
		unmountIntro: () => introCleanups.forEach((cleanup) => cleanup()),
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

test("shared customer lookup distinguishes known, unknown, and failed requests", async () => {
	for (const [response, expected] of [
		[{ ok: true, json: async () => ({ found: true }) }, "found"],
		[{ ok: true, json: async () => ({ found: false }) }, "unknown"],
		[{ ok: false }, "unavailable"],
		[null, "unavailable"],
	]) {
		const exports = {};
		vm.runInNewContext(sessionSource, { exports, require: () => types, fetch: async () => { if (!response) throw new Error("offline"); return response; } });
		assert.equal(await exports.checkKnownCustomer("Zalo", "linh_123"), expected);
	}
});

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

test("Phone delegates the full call lifecycle to the full-screen conversation pane", async () => {
	const sent = [];
	const uploads = [];
	let restarted = 0;
	const runtime = { chat: {
		messages: [], sessionStatus: "active", sessionInitialized: true, loading: false,
		sendMessage: (...args) => sent.push(args),
		transcribeAndSend: (...args) => uploads.push(args),
		endSession: async () => ({ status: "finalized" }),
		startNewSession: () => restarted++,
	} };
	const chat = drawer({ ...guest, channel: "Phone", name: "Linh" }, { nonce: 1 }, runtime);
	const phone = chat.stage();
	assert.equal(phone.type.name, "PhoneConversation");
	const pane = elements(chat.mount(phone)).find((node) => node.type?.name === "ConversationPane");
	assert.ok(pane);
	assert.equal(pane.props.channel, "Phone");
	assert.equal(pane.props.customerName, "Linh");
	assert.equal(pane.props.active, true);
	assert.equal(pane.props.onEnd, runtime.chat.endSession);
	assert.equal((await pane.props.onEnd()).status, "finalized");
	pane.props.onRestart();
	assert.equal(restarted, 1);
	pane.props.onStreamFinal("hello");
	assert.equal(sent[0][2], "asr_transcript");
	const file = { name: "voice.ogg", type: "audio/ogg" };
	pane.props.onUpload(file);
	assert.equal(uploads[0][0], file);
	pane.props.onUpload({ name: "script.exe", type: "application/octet-stream" });
	assert.equal(uploads.length, 1);
});

test("hidden, busy, and ended phone calls cannot send audio; text channels keep their composer", () => {
	for (const state of [{ open: false }, { loading: true }, { transcribing: true }, { sessionInitialized: false }, { sessionStatus: "ending" }, { sessionStatus: "ended" }]) {
		let sends = 0;
		const runtime = { ...state, chat: { messages: [], sessionStatus: "active", sessionInitialized: true, loading: false, ...state, sendMessage: () => sends++ } };
		const chat = drawer({ ...guest, channel: "Phone" }, { nonce: 1 }, runtime);
		const pane = elements(chat.mount(chat.stage())).find((node) => node.type?.name === "ConversationPane");
		pane.props.onStreamFinal("late speech");
		assert.equal(sends, 0);
		if (state.open === false) assert.equal(pane.props.active, false);
	}
	for (const channel of ["Guest", "Zalo", "Facebook"]) {
		const runtime = { chat: { messages: [], sessionStatus: "active", sessionInitialized: true, loading: false } };
		const chat = drawer({ ...guest, channel }, { nonce: 1 }, runtime);
		assert.ok(elements(chat.stage()).some((node) => node.props?.id === "storefront-composer"));
	}
});

for (const channel of ["Zalo", "Facebook", "Phone"]) {
	test(`${channel}: popup requires a name and saves it only after a successful lookup`, async () => {
		const lookups = [];
		const chat = drawer(null, { channel, nonce: 1 }, { lookup: async (...args) => { lookups.push(args); return "found"; } });
		let nodes = elements(chat.intro());
		await nodes.find((node) => node.type === "form").props.onSubmit({ preventDefault() {} });
		assert.equal(lookups.length, 0);
		assert.equal(chat.saved(), null);
		nodes.find((node) => node.props?.id === "storefront-name").props.onChange({ target: { value: "  Linh  " } });
		nodes.find((node) => node.props?.id === "storefront-identity").props.onChange({ target: { value: channel === "Phone" ? "0901234567" : "linh_123" } });
		nodes = elements(chat.intro());
		await nodes.find((node) => node.type === "form").props.onSubmit({ preventDefault() {} });
		assert.equal(lookups.length, 1);
		assert.equal(lookups[0][0], channel);
		assert.equal(chat.saved().name, "Linh");
		assert.equal(chat.saved().channel, channel);
	});
}

test("unknown and unavailable identities do not sign in; stale lookups cannot start a session", async () => {
	for (const outcome of ["unknown", "unavailable"]) {
		const chat = drawer(null, { channel: "Zalo", nonce: 1 }, { lookup: async () => outcome });
		let nodes = elements(chat.intro());
		nodes.find((node) => node.props?.id === "storefront-name").props.onChange({ target: { value: "Linh" } });
		nodes.find((node) => node.props?.id === "storefront-identity").props.onChange({ target: { value: "linh_123" } });
		nodes = elements(chat.intro());
		await nodes.find((node) => node.type === "form").props.onSubmit({ preventDefault() {} });
		assert.equal(chat.saved(), null);
		assert.ok(elements(chat.intro()).some((node) => node.props?.role === "alert" && node.props.children === outcome));
	}
	let resolve;
	const chat = drawer(null, { channel: "Zalo", nonce: 1 }, { lookup: () => new Promise((done) => { resolve = done; }) });
	let nodes = elements(chat.intro());
	nodes.find((node) => node.props?.id === "storefront-name").props.onChange({ target: { value: "Linh" } });
	nodes.find((node) => node.props?.id === "storefront-identity").props.onChange({ target: { value: "linh_123" } });
	const pending = elements(chat.intro()).find((node) => node.type === "form").props.onSubmit({ preventDefault() {} });
	chat.unmountIntro();
	resolve("found");
	await pending;
	assert.equal(chat.saved(), null);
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

test("popup quick replies do not return after the customer has sent a message", () => {
	const runtime = { chat: { messages: [], sessionStatus: "active", sessionInitialized: true, loading: false } };
	const chat = drawer(guest, { nonce: 1 }, runtime);
	const suggestions = (tree) => elements(tree).some((node) => node.props?.className === "mb-2.5 flex flex-wrap gap-1.5");
	assert.equal(suggestions(chat.stage()), true);
	runtime.chat.messages = [{ id: "u1", role: "user", text: "hello" }];
	assert.equal(suggestions(chat.stage()), false);
	runtime.chat.messages.push({ id: "a1", role: "assistant", text: "hi" });
	assert.equal(suggestions(chat.stage()), false);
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
