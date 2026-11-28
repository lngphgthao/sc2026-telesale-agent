import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import vm from "node:vm";
import { advisedByReply } from "../src/features/conversations/customer/components/advised-match.ts";
import { formatTurnTime } from "../src/features/conversations/customer/types.ts";

const require = createRequire(import.meta.url);
const { loadBindings, transform } = require("next/dist/build/swc");
await loadBindings();
const product = { sku: "SKU-A", name: "AirPure X" };
const assistant = { id: "a1", from: "assistant", text: "AirPure X: 1.000.000đ", time: "12:00" };
const customer = { id: "u1", from: "customer", text: "Tư vấn giúp tôi", time: "12:00" };
const chat = { messages: [], sessionInitialized: true, sessionStatus: "active", callBrief: { products_advised: [{ sku: product.sku }] } };
const modules = {
	"react/jsx-runtime": require("react/jsx-runtime"),
	react: {
		useState: (value) => [typeof value === "function" ? value() : value, () => {}],
		useRef: (current) => ({ current }),
		useMemo: (factory) => factory(),
		useEffect() {},
	},
	"next/navigation": { useRouter: () => ({}) },
	"@/features/conversations/hooks/use-chat-stream": { useChatStream: () => chat },
	"@/features/conversations/hooks/use-streaming-asr": { useStreamingAsr: () => ({ phase: "idle", cancel() {} }) },
	"@/lib/i18n": { MESSAGES: { vi: { customer: {} } } },
	"@/lib/i18n/provider": { useI18n: () => ({ t: {
		common: {},
		customer: { status: {}, quickReplies: [{ label: "Tư vấn", text: "Tư vấn giúp tôi" }] },
		channels: Object.fromEntries(["Guest", "Zalo", "Facebook", "Phone"].map((c) => [c, {}])),
	} }) },
	"./advice-panel": { useCatalog: () => [product], AdvicePanel: function AdvicePanel() {} },
	"./advised-match": { advisedByReply },
	"./advised-products": { AdvisedProducts: function AdvisedProducts() {} },
	"../types": { formatTurnTime },
	"@/features/authentication/portal/channels": { chatScope: () => "guest", chatChannel: () => "web_chat", chatIdentity: () => ({}), chatMetadata: () => ({}) },
};

async function load(file, extra = "") {
	const { code } = await transform(readFileSync(new URL(`../src/features/conversations/customer/components/${file}`, import.meta.url), "utf8") + extra, {
		filename: file,
		jsc: { parser: { syntax: "typescript", tsx: true }, transform: { react: { runtime: "automatic" } } },
		module: { type: "commonjs" },
	});
	const exports = {};
	vm.runInNewContext(code, { exports, require: (name) => modules[name] ?? {} });
	return exports;
}

const paneModule = await load("conversation-pane.tsx");
modules["./conversation-pane"] = paneModule;
const { ConnectedCustomer } = await load("customer-experience.tsx", "\nexport { ConnectedCustomer };");

function elements(tree) {
	if (!tree || typeof tree !== "object") return [];
	return [tree, ...[tree.props?.children].flat(Infinity).flatMap(elements)];
}

const props = { channel: "Guest", customerName: "Linh", turns: [], ended: false, busy: false, connecting: false, failed: false, transcribing: false, onSend() {}, onStreamFinal() {}, onUpload() {}, onEnd() {}, onRestart() {}, onNotify() {} };

test("full-screen recommendations remain in the sidebar and do not render inside assistant replies", () => {
	chat.messages = [{ id: "a1", role: "assistant", text: assistant.text }];
	const nodes = elements(ConnectedCustomer({ session: { channel: "Guest", name: "Linh", identity: "guest" } }));
	const pane = nodes.find((node) => node.type === paneModule.ConversationPane);
	const sidebar = nodes.find((node) => node.type?.name === "AdvicePanel");
	assert.equal(sidebar.props.callBrief, chat.callBrief);
	assert.equal(pane.props.advised, undefined);
	assert.ok(!elements(paneModule.ConversationPane(pane.props)).some((node) => node.type?.name === "AdvisedProducts"));
	assert.ok(elements(paneModule.ConversationPane({ ...props, turns: [assistant], advised: [product.sku] })).some((node) => node.type?.name === "AdvisedProducts"));
});

test("quick replies appear only before the first customer message, including restored conversations", () => {
	for (const [turns, ended, expected] of [[[], false, true], [[assistant], false, true], [[customer], false, false], [[customer, assistant], false, false], [[], true, false]]) {
		const nodes = elements(paneModule.ConversationPane({ ...props, turns, ended }));
		assert.equal(nodes.some((node) => node.props?.className === "quick-replies"), expected);
	}
});
