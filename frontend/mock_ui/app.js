"use strict";

const icons = {
	inbox:
		'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 13h5l2 3h4l2-3h5"/>',
	users:
		'<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2M16 5a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 5"/>',
	book: '<path d="M12 5v15M12 5C9 3 6 3 3 4v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1Z"/>',
	chart: '<path d="M4 3v18h17M8 16v-5m5 5V7m5 9V4"/>',
	help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.6 2.3c-1 .5-1.1 1.2-1.1 2.2M12 17h.01"/>',
	shield:
		'<path d="M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6Z"/><path d="m8 12 3 3 5-6"/>',
	plus: '<path d="M12 5v14M5 12h14"/>',
	sliders:
		'<path d="M4 7h7m4 0h5M4 17h2m4 0h10"/><circle cx="13" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
	search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
	verified:
		'<path d="m12 2 3 2 3 .5 1 3 2 2.5-1 3 .1 3-3 1-2 3-3-1-3 1-2-3-3-1 .1-3-1-3 2-2.5 1-3 3-.5Z"/><path d="m8 11 3 3 5-5"/>',
	spark:
		'<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5ZM20 2v4m-2-2h4"/>',
	"arrow-up-right": '<path d="M6 18 18 6M6 6h12v12"/>',
	"arrow-up": '<path d="M12 19V5m-6 6 6-6 6 6"/>',
	paperclip:
		'<path d="m8 12 6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l9-9m-3 13 8-8"/>',
	calendar:
		'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 11h18m-13 5h3"/>',
	headphones:
		'<path d="M4 14v-3a8 8 0 0 1 16 0v3M4 13H3v7h4v-7Zm16 0h1v7h-4v-7Z"/>',
	check: '<path d="m5 12 4 4L19 6"/>',
	"check-circle": '<circle cx="12" cy="12" r="9"/><path d="m7 12 3 3 7-7"/>',
	history: '<path d="M3 11a9 9 0 1 1 2 7M3 4v7h7m2-4v6l4 2"/>',
	expand: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
	lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/>',
	x: '<path d="m6 6 12 12M6 18 18 6"/>',
	home: '<path d="m3 10 9-7 9 7v11h-7v-7h-4v7H3Z"/>',
	wallet:
		'<rect x="3" y="5" width="18" height="15" rx="3"/><path d="M16 11h5v5h-5a2.5 2.5 0 0 1 0-5ZM4 5V3h13"/>',
	leaf: '<path d="M4 20 17 7M5 17C-1 7 10 3 21 3c0 11-4 22-14 16"/>',
	alert: '<path d="m12 3 10 18H2Z"/><path d="M12 9v5m0 3h.01"/>',
};

const $ = (selector) => document.querySelector(selector);

const escapeHtml = (value) =>
	String(value).replace(
		/[&<>"']/g,
		(c) =>
			({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
				c
			],
	);
const icon = (name) =>
	`<svg viewBox="0 0 24 24" aria-hidden="true">${icons[name] || icons.spark}</svg>`;
function hydrateIcons(root = document) {
	root.querySelectorAll("[data-icon]").forEach((el) => {
		el.innerHTML = icon(el.dataset.icon);
	});
}

// Dữ liệu tool giả lập chỉ phục vụ trình diễn; không phải catalog hoặc kết quả đánh giá thật.
const toolFixtures = Object.freeze({
	on: "2026-10-15",
	quote: {
		name: "Máy lọc không khí A1",
		variant: "Trắng · A1-W",
		qty: 1,
		total: "2.490.000 ₫",
		payment: "COD",
		stock: "Còn hàng",
	},
	callbacks: [
		{
			value: "2026-10-16T09:00:00+07:00",
			label: "Thứ Sáu, 16/10/2026 · 09:00",
		},
		{
			value: "2026-10-16T14:00:00+07:00",
			label: "Thứ Sáu, 16/10/2026 · 14:00",
		},
	],
});

const channels = {
	hotline: "Hotline",
	zalo_oa: "Zalo OA",
	chat_fanpage: "Facebook",
};

const memoryLabels = {
	working: "Trong phiên",
	profile: "Hồ sơ dài hạn",
	episodic: "Tóm tắt phiên",
};

const sessions = [
	{
		id: "NT-028",
		customerId: "demo-ma",
		name: "Minh Anh",
		initials: "MA",
		tone: "peach",
		channel: "zalo_oa",
		contact: "•••• 6829",
		visits: 2,
		status: "active",
		verified: true,
		preview: "Mình muốn xem lại máy lọc hôm trước.",
		facts: [
			["home", "Không gian sống", "Phòng ngủ · 25 m²"],
			["wallet", "Ngân sách đã xác nhận", "Khoảng 3 triệu đồng"],
			["leaf", "Điều khách quan tâm", "Máy chạy êm, dễ vệ sinh"],
		],
		messages: [
			{
				role: "customer",
				text: "Chào shop, mình muốn xem lại máy lọc không khí hôm trước nhé.",
				time: "09:41",
			},
			{
				role: "agent",
				text: "Chào chị, em là Nối, trợ lý AI của cửa hàng. Lần trước chị tìm máy cho phòng ngủ 25 m² và ưu tiên chạy êm, đúng không ạ?",
				time: "09:41",
			},
			{
				role: "customer",
				text: "Đúng rồi, ngân sách mình vẫn khoảng 3 triệu. Có mẫu nào phù hợp không?",
				time: "09:42",
			},
			{
				role: "agent",
				text: "Dạ, em sẽ kiểm tra lại sản phẩm và tình trạng hiện tại trước khi tư vấn cho chị nhé.",
				time: "09:42",
			},
		],
		memories: [
			{
				kind: "working",
				sessionId: "NT-028",
				time: "Hôm nay · 09:42",
				title: "Xác nhận ngân sách 3 triệu",
				detail: "Khách chủ động xác nhận trong lượt mới.",
			},
			{
				kind: "profile",
				time: "12/10 · 15:24",
				title: "Ưu tiên không gian yên tĩnh",
				detail: "Máy chạy êm, dùng trong phòng ngủ.",
			},
			{
				kind: "episodic",
				time: "12/10 · 15:30",
				title: "Cuộc trò chuyện đầu tiên",
				detail: "Đã tư vấn nhu cầu, chưa chốt sản phẩm.",
			},
		],
	},
	{
		id: "NT-027",
		customerId: "demo-qh",
		name: "Quang Huy",
		initials: "QH",
		tone: "olive",
		channel: "hotline",
		contact: "•••• 2104",
		visits: 1,
		status: "active",
		verified: true,
		preview: "Chiều mai gọi lại cho mình nhé.",
		facts: [
			["calendar", "Mong muốn", "Gọi lại vào chiều mai"],
			["headphones", "Kênh liên hệ", "Hotline · Danh tính đã xác nhận"],
		],
		messages: [
			{
				role: "customer",
				text: "Mình đang bận, chiều mai gọi lại tư vấn giúp mình nhé.",
				time: "09:38",
			},
			{
				role: "agent",
				text: "Em là Nối, trợ lý AI. Em sẽ kiểm tra khung giờ có thể hẹn và xác nhận lại với anh ạ.",
				time: "09:38",
			},
		],
		memories: [
			{
				kind: "working",
				sessionId: "NT-027",
				time: "Hôm nay · 09:38",
				title: "Khách muốn gọi lại chiều mai",
				detail: "Chưa có lịch được xác nhận.",
			},
		],
	},
	{
		id: "NT-026",
		customerId: "demo-lan",
		name: "Số dùng chung",
		initials: "?",
		tone: "lavender",
		channel: "chat_fanpage",
		contact: "Danh tính chưa xác nhận",
		visits: 1,
		status: "active",
		verified: false,
		preview: "Mình hỏi tiếp đơn hàng lần trước.",
		facts: [],
		messages: [
			{
				role: "customer",
				text: "Mình muốn hỏi tiếp về đơn hàng lần trước.",
				time: "09:35",
			},
			{
				role: "agent",
				text: "Em là Nối, trợ lý AI. Anh/chị cho em xin tên đã đăng ký để em hỗ trợ đúng người được không ạ?",
				time: "09:35",
			},
		],
		memories: [],
	},
];

let selectedId = sessions[0].id;
let channelFilter = "all";
let memoryFilter = "all";
let toastTimer;
let newSequence = 29;
const current = () => sessions.find((s) => s.id === selectedId);
const mask = (text) =>
	String(text)
		.replace(
			/\b(?:\+?84|0)[\d .-]{8,15}\d\b/g,
			(v) => "•••• " + v.replace(/\D/g, "").slice(-4),
		)
		.replace(
			/\b\d(?:[ .-]?\d){8,18}\b/g,
			(v) => "•••• " + v.replace(/\D/g, "").slice(-4),
		);

function toast(text) {
	const el = $("#toast");
	el.textContent = text;
	el.hidden = false;
	clearTimeout(toastTimer);
	toastTimer = setTimeout(() => {
		el.hidden = true;
	}, 4500);
}
function openDialog(title, content) {
	$("#dialog-content").innerHTML =
		`<h2 id="dialog-title">${escapeHtml(title)}</h2>${content}`;
	hydrateIcons($("#action-dialog"));
	if (!$("#action-dialog").open) $("#action-dialog").showModal();
}
function closeDialog() {
	$("#action-dialog").close();
}
function memoryMarkup(items) {
	return items.length
		? items
				.map(
					(m) =>
						`<li class="memory-item"><small>${escapeHtml(m.time)}</small><strong>${escapeHtml(m.title)}</strong><p>${escapeHtml(m.detail)}</p><span class="tag ${m.kind === "working" ? "" : "gray"}">${m.kind === "working" && m.sessionId !== current().id ? "Phiên trước" : memoryLabels[m.kind]}</span></li>`,
				)
				.join("")
		: '<li class="empty">Chưa có dấu nhớ được phép hiển thị.</li>';
}
function renderMemory() {
	const s = current();
	$("#memory-list").innerHTML = memoryMarkup(
		s.verified && !s.deleted
			? s.memories.filter(
					(m) =>
						memoryFilter === "all" ||
						(m.kind === memoryFilter &&
							(m.kind !== "working" || m.sessionId === s.id)),
				)
			: [],
	);
}
function renderInbox() {
	const query = $("#inbox-search").value.trim().toLocaleLowerCase("vi");
	const filtered = sessions.filter(
		(s) =>
			(channelFilter === "all" || s.channel === channelFilter) &&
			`${s.name} ${s.preview}`.toLocaleLowerCase("vi").includes(query),
	);
	$("#inbox-count").textContent = String(filtered.length).padStart(2, "0");
	$("#active-count").textContent = sessions.filter(
		(s) => s.status === "active",
	).length;
	$("#session-list").innerHTML = filtered.length
		? filtered
				.map(
					(s) =>
						`<button class="session-item ${s.id === selectedId ? "selected" : ""}" data-session="${s.id}" aria-pressed="${s.id === selectedId}"><div class="session-top"><span class="avatar ${s.tone}">${escapeHtml(s.initials)}</span><span class="session-meta"><strong>${escapeHtml(s.name)}</strong><small>${s.verified ? (s.visits > 1 ? "Khách quay lại" : "Khách mới") : "Cần xác nhận"}</small></span><span class="session-time">${s.messages.at(-1)?.time || "09:42"}</span></div><p class="session-preview">${escapeHtml(s.preview)}</p><div class="session-bottom"><span class="tag ${!s.verified ? "amber" : s.status === "active" ? "" : "gray"}">${!s.verified ? "Chờ xác nhận" : s.status === "ended" ? "Đã kết thúc" : s.status === "handoff" ? "Đã chuyển tiếp" : "AI đang hỗ trợ"}</span><span class="channel-symbol">${channels[s.channel]}</span></div></button>`,
				)
				.join("")
		: '<p class="empty">Không có hội thoại phù hợp.<br>Thử tên khác hoặc đổi bộ lọc.</p>';
}
function renderBrief() {
	const s = current();
	$(".brief-state").textContent = s.deleted
		? "Đã xóa"
		: s.verified
			? "Sẵn sàng"
			: "Đang khóa";
	$("#brief-caption").textContent = s.deleted
		? "Khách đã yêu cầu xóa dữ liệu"
		: s.verified
			? `Ngữ cảnh cho lần kết nối thứ ${s.visits}`
			: "Bảo vệ ngữ cảnh của người dùng chung";
	$("#brief-content").innerHTML = !s.verified
		? `<div class="identity-lock"><p>Chưa tải hồ sơ hoặc ký ức. Xác nhận danh tính trước khi tiếp tục.</p><button class="button" id="verify-identity">Xác nhận danh tính ${icon("arrow-up-right")}</button></div>`
		: s.deleted
			? '<div class="dialog-notice">Hồ sơ và dấu nhớ trong bản mẫu đã được xóa.</div>'
			: `<div class="brief-facts">${s.facts.map(([symbol, label, value]) => `<div class="fact">${icon(symbol)}<div><small>${escapeHtml(label)}</small><strong>${escapeHtml(value)}</strong></div></div>`).join("") || "<p>Chưa có hồ sơ. Lắng nghe để bắt đầu.</p>"}</div><div class="freshness">${icon("alert")}<span>${s.visits > 1 ? "Giá & tồn kho cần tra lại. Không dùng báo giá từ phiên trước." : "Chỉ xác nhận lịch và thông tin kinh doanh sau khi tra công cụ."}</span></div>`;
	$("#brief-ready").textContent = s.verified
		? "Ngữ cảnh minh họa · Không phải dữ liệu thật"
		: "Chưa nạp bộ nhớ · Chờ xác nhận";
}
function messageMarkup(message, session) {
	if (message.role === "system")
		return `<div class="system-event">${icon("check-circle")}${escapeHtml(message.text)}</div>`;
	if (message.role === "audio")
		return `<div class="audio-message"><strong>${icon("headphones")} ${escapeHtml(message.name)}</strong><audio controls src="${escapeHtml(message.url)}" aria-label="Bản ghi âm tải lên"></audio><small>Phát trên thiết bị · Chưa chạy ASR</small><button class="button small" data-sample-transcript="${message.id}" ${session.status !== "active" || message.used ? "disabled" : ""}>${message.used ? "Đã dùng bản chép mẫu" : "Thử luồng với bản chép mẫu"}</button></div>`;
	return `<article class="message ${message.role}"><div class="message-label">${message.role === "agent" ? '<span class="ai-mark">n</span> Nối <span class="tag gray">AI</span>' : escapeHtml(session.name)}</div><div class="bubble">${escapeHtml(message.text).replace(/\n/g, "<br>")}${message.source ? `<div class="tool-source">${icon("check-circle")}${escapeHtml(message.source)} · minh họa · on=${toolFixtures.on}</div>` : ""}</div><span class="message-time">${escapeHtml(message.time || "09:43")}${message.role === "agent" ? " · Đã gửi" : ""}</span></article>`;
}
function renderTranscript(scroll = false) {
	const s = current();
	const el = $("#transcript");
	const oldScroll = el.scrollTop;
	el.innerHTML = `<div class="day-separator">Hôm nay, 15 tháng 10</div><div class="system-event">${icon(s.verified ? "check-circle" : "lock")}${s.verified ? "Đã nhận diện khách hàng · Call Brief sẵn sàng" : "Thông tin dùng chung · Đang chờ xác nhận"}</div>${s.messages.map((m) => messageMarkup(m, s)).join("")}`;
	el.scrollTop = scroll ? el.scrollHeight : oldScroll;
}
function renderSession(scroll = false) {
	const s = current();
	$("#conversation-name").innerHTML =
		escapeHtml(s.name) + (s.verified ? icon("verified") : "");
	$("#conversation-avatar").className = `avatar ${s.tone}`;
	$("#conversation-avatar").textContent = s.initials;
	$("#conversation-subtitle").textContent =
		`${s.verified ? (s.visits > 1 ? "Khách quay lại" : "Khách mới") : "Chờ xác nhận"} · ${s.contact}`;
	$("#conversation-channel").textContent = channels[s.channel];
	$("#session-number").textContent = `Phiên #${s.id} · Lần ghé thứ ${s.visits}`;
	$("#session-status").innerHTML =
		`<b class="live-dot"></b> ${s.status === "ended" ? "Phiên đã kết thúc" : s.status === "handoff" ? "Chuyên viên tiếp nhận · Minh họa" : "AI đang hỗ trợ"}`;
	$("#suggestion").hidden = s.status !== "active";
	$("#suggestion-text").textContent = !s.verified
		? "Xác nhận tên đăng ký trước khi nạp bộ nhớ."
		: s.channel === "hotline"
			? "Chọn giờ gọi lại từ lịch khả dụng."
			: s.quoted
				? "Đọc lại đơn và xác nhận trước khi tạo."
				: "Tra sản phẩm phù hợp ngân sách đã xác nhận.";
	[
		"#message-input",
		".send-button",
		"#upload-button",
		"#callback-button",
		"#handoff-button",
	].forEach((id) => {
		$(id).disabled = s.status !== "active";
	});
	$("#end-button").disabled = s.status === "ended";
	renderInbox();
	renderTranscript(scroll);
	renderBrief();
	renderMemory();
}
function addMemory(title, detail, kind = "working") {
	const s = current();
	if (s.verified && !s.deleted)
		s.memories.unshift({
			kind,
			sessionId: s.id,
			time: "Hôm nay · 09:43",
			title: mask(title),
			detail: mask(detail),
		});
}
function addMessage(role, text, source) {
	const s = current();
	s.messages.push({ role, text: mask(text), source, time: "09:43" });
	if (role === "customer") s.preview = mask(text);
}
function switchSession(id) {
	selectedId = id;
	$("#message-input").value = "";
	renderSession();
	showView("workspace");
}

function showView(name) {
	document.querySelectorAll(".view").forEach((el) => {
		el.hidden = el.id !== `view-${name}`;
	});
	document.querySelectorAll("[data-view]").forEach((el) => {
		const active = el.dataset.view === name;
		el.classList.toggle("active", active);
		if (active) el.setAttribute("aria-current", "page");
		else el.removeAttribute("aria-current");
	});
	$("#breadcrumb-page").textContent = {
		workspace: "Hội thoại",
		customers: "Khách hàng",
		knowledge: "Tri thức",
		evaluation: "Đánh giá",
	}[name];
	if (name === "customers") renderCustomers();
	if (name === "knowledge") renderKnowledge();
	if (name === "evaluation") renderEvaluation();
}
function renderCustomers() {
	$("#view-customers").innerHTML =
		`<div class="content-header"><div><h2>Nhớ một người. Hiểu một hành trình.</h2><p>Hồ sơ minh họa liên kết theo danh tính đã xác nhận, không chỉ theo số liên hệ.</p></div><span class="tag">Dữ liệu trên thiết bị</span></div><div class="directory">${sessions
			.filter(
				(s, index) =>
					s.verified &&
					sessions.findIndex((item) => item.customerId === s.customerId) ===
						index,
			)
			.map(
				(s) =>
					`<article class="panel directory-card"><div class="avatar ${s.tone}">${escapeHtml(s.initials)}</div><h3>${escapeHtml(s.name)}</h3><p>${escapeHtml(s.contact)} · ${channels[s.channel]}</p><span class="tag ${s.deleted ? "gray" : ""}">${s.deleted ? "Đã xóa bộ nhớ" : s.visits > 1 ? "Khách quay lại" : "Khách mới"}</span><div class="data-rows"><div class="data-row"><span>Số lần kết nối</span><strong>${s.visits}</strong></div><div class="data-row"><span>Dấu nhớ</span><strong>${s.deleted ? 0 : s.memories.length}</strong></div><div class="data-row"><span>Danh tính</span><strong>Đã xác nhận</strong></div></div><button class="button" data-open-customer="${s.id}">Mở cuộc trò chuyện ${icon("arrow-up-right")}</button></article>`,
			)
			.join("")}</div>`;
}
function renderKnowledge() {
	const q = toolFixtures.quote;
	$("#view-knowledge").innerHTML =
		`<div class="content-header"><div><h2>Tư vấn có căn cứ.</h2><p>Nguồn được đối chiếu theo ngày cuộc gọi: 15/10/2026. Tất cả nội dung dưới đây là minh họa.</p></div><span class="tag orange">Tool fixtures · Không phải catalog thật</span></div><div class="knowledge-grid"><section class="panel knowledge-card"><span class="eyebrow">ĐỀ XUẤT SẢN PHẨM</span><h3>${q.name}</h3><p>Mẫu sản phẩm để trình diễn tư vấn → kiểm tra tồn kho → đọc lại đơn → xác nhận.</p><div class="order-summary"><div class="data-rows"><div class="data-row"><span>Biến thể</span><strong>${q.variant}</strong></div><div class="data-row"><span>Tình trạng</span><strong>${q.stock}</strong></div><div class="data-row"><span>Tổng báo giá · SL ${q.qty}</span><strong>${q.total}</strong></div><div class="data-row"><span>Thanh toán được trả về</span><strong>${q.payment}</strong></div></div></div><div class="dialog-notice">catalog.search + inventory.check · on=${toolFixtures.on} · kết quả giả lập cố định</div><div class="dialog-actions"><button class="button primary" id="knowledge-quote">Thử tư vấn trong hội thoại ${icon("arrow-up-right")}</button></div></section><section class="panel knowledge-card"><span class="eyebrow">THƯ VIỆN CHÍNH SÁCH</span><h3>Đúng ngữ cảnh. Đúng thời điểm.</h3><details class="policy-item" open><summary>Giao hàng & thanh toán</summary><p>Giá, phí, ngày giao và điều kiện COD cần lấy từ công cụ tại thời điểm tư vấn. Không suy ra từ trí nhớ.</p><small>Minh họa thiết kế · Cần nối nguồn BTC</small></details><details class="policy-item"><summary>Đổi trả · phiên bản hiện hành</summary><p>Tra chính sách theo ngày đơn hàng. Hiển thị nguồn và phiên bản trước khi phản hồi.</p><small>Trạng thái: hiện hành · Nội dung nguyên tắc M1</small></details><details class="policy-item"><summary>Kho lưu trữ · chính sách cũ</summary><p>Chỉ dùng bản cũ cho đơn trong thời gian hiệu lực tương ứng. Không dùng làm chính sách mặc định cho đơn mới.</p><small>Lưu trữ · Chỉ đọc · Chưa có dữ liệu chính sách thật</small></details><details class="policy-item"><summary>Quyền riêng tư & dữ liệu</summary><p>Ẩn thông tin định danh nhạy cảm trong giao diện và dấu nhớ. Khách có thể yêu cầu xóa bộ nhớ qua cuộc trò chuyện.</p></details></section></div>`;
}
function renderEvaluation() {
	$("#view-evaluation").innerHTML =
		`<div class="content-header"><div><h2>Chất lượng phải có bằng chứng.</h2><p>Không gian theo dõi M1. Chỉ hiển thị số liệu khi có trace và evaluator thật.</p></div><span class="tag amber">Chưa chạy đánh giá</span></div><div class="metric-grid">${[
			["RQR", "Câu hỏi lặp thừa"],
			["CCR", "Dùng đúng ngữ cảnh"],
			["TSR", "Hoàn thành tác vụ"],
			["HR", "Phát ngôn thiếu căn cứ"],
		]
			.map(
				([name, label]) =>
					`<article class="panel metric-card"><h3>${name} · ${label}</h3><strong>—</strong><p>Chờ kết quả reference_eval.py</p></article>`,
			)
			.join(
				"",
			)}</div><div class="panel table-scroll"><table class="evaluation-table"><caption class="sr-only">Các cổng nghiệm thu M1</caption><thead><tr><th>HẠNG MỤC M1</th><th>YÊU CẦU</th><th>KẾT QUẢ</th><th>TRẠNG THÁI</th></tr></thead><tbody>${[
			["Call Brief", "p95 ≤ 5 giây"],
			["Phản hồi đầu tiên", "p95 ≤ 3 giây"],
			["Toàn bộ phản hồi", "p95 ≤ 8 giây"],
			["ASR local", "WER · CER · Entity Accuracy"],
			["An toàn", "Không lộ PII / thông tin nội bộ"],
		]
			.map(
				([name, target]) =>
					`<tr><td>${name}</td><td>${target}</td><td>—</td><td><span class="tag gray">Chưa đo</span></td></tr>`,
			)
			.join(
				"",
			)}</tbody></table></div><div class="evaluation-note">Ngưỡng latency: tối thiểu 100 lượt, bỏ 3 lượt warm-up. Bản mẫu này không chạy LLM, ASR hay evaluator và không tạo số liệu báo cáo A.6.</div>`;
}

function showIdentity() {
	openDialog(
		"Đúng người, đúng câu chuyện.",
		'<p>Thông tin liên hệ này có nhiều người sử dụng. Nhập tên đăng ký để tiếp tục, không tiết lộ hồ sơ người khác.</p><form id="identity-form"><label>Tên đăng ký <input name="name" required autocomplete="off" placeholder="Tên demo: Lan" maxlength="50"></label><p id="identity-error" role="alert"></p><div class="dialog-actions"><button class="button primary" type="submit">Xác nhận tên</button></div></form>',
	);
}
function showQuote() {
	const s = current();
	if (s.status !== "active")
		return toast("Phiên đã dừng. Hãy tạo cuộc trò chuyện mới.");
	if (!s.verified) return showIdentity();
	const q = toolFixtures.quote;
	addMessage(
		"agent",
		`Trong dữ liệu minh họa, ${q.name}, bản ${q.variant}, đang ${q.stock.toLowerCase()}. Tổng cho ${q.qty} sản phẩm là ${q.total}, thanh toán ${q.payment}. Chị có muốn xem lại thông tin đơn trước khi xác nhận không ạ?`,
		"catalog.search + inventory.check",
	);
	s.quoted = true;
	addMemory(
		"Đã tra lại sản phẩm & tồn kho",
		"Kết quả tool giả lập theo ngày cuộc gọi, không dùng giá cũ.",
	);
	renderSession(true);
}
function showOrder() {
	const s = current();
	if (!s.verified || s.status !== "active") return;
	if (!s.quoted) return showQuote();
	if (s.orderCreated) return toast("Đơn mẫu đã được xác nhận trong phiên này.");
	const q = toolFixtures.quote;
	openDialog(
		"Đọc lại đơn trước khi chốt.",
		`<p>Đây là đơn giả lập. Chỉ tạo sau khi khách xác nhận đầy đủ nội dung.</p><div class="order-summary"><div class="data-rows"><div class="data-row"><span>Sản phẩm</span><strong>${q.name}</strong></div><div class="data-row"><span>Biến thể / Số lượng</span><strong>${q.variant} / ${q.qty}</strong></div><div class="data-row"><span>Tổng tiền / Thanh toán</span><strong>${q.total} / ${q.payment}</strong></div></div></div><p>Địa chỉ giao hàng: chưa thu thập trong bản mẫu; không tạo đơn thật.</p><div class="dialog-actions"><button class="button" data-close-dialog>Quay lại</button><button class="button primary" id="confirm-order">Khách xác nhận · Tạo đơn mẫu</button></div>`,
	);
}
function showCallback() {
	if (!current().verified) return showIdentity();
	openDialog(
		"Hẹn lại, đúng lúc.",
		`<p>Chọn một khung giờ từ kết quả schedule.callback giả lập. Không gửi lịch hoặc gọi điện thật.</p><form id="callback-form"><label>Khung giờ khả dụng · GMT+7<select name="slot">${toolFixtures.callbacks.map((slot) => `<option value="${slot.value}">${slot.label}</option>`).join("")}</select></label><div class="dialog-notice">Ngày gọi gốc: 15/10/2026 · Chỉ hiển thị khung giờ mẫu trong giờ làm việc.</div><div class="dialog-actions"><button class="button" type="button" data-close-dialog>Quay lại</button><button class="button primary" type="submit">Xác nhận lịch mẫu</button></div></form>`,
	);
}
function showHandoff() {
	if (!current().verified) return showIdentity();
	openDialog(
		"Chuyển tiếp, không đứt mạch.",
		'<p>Chỉ chuyển khi cần chuyên viên. Brief đã có ngữ cảnh để khách không phải kể lại.</p><form id="handoff-form"><label>Lý do chuyển<select name="reason"><option>Vấn đề y tế hoặc an toàn</option><option>Yêu cầu ngoài phạm vi hỗ trợ</option><option>Lỗi hệ thống cần xử lý</option><option>Yêu cầu giảm giá cần quản lý</option></select></label><label>Brief chuyển tiếp<textarea name="brief" rows="3" required maxlength="500">Khách cần chuyên viên hỗ trợ. Tiếp nối nhu cầu đã xác nhận trong phiên; không yêu cầu nhắc lại thông tin nhạy cảm.</textarea></label><div class="dialog-actions"><button class="button" type="button" data-close-dialog>Quay lại</button><button class="button primary" type="submit">Chuyển tiếp mô phỏng</button></div></form>',
	);
}
function showMemory() {
	openDialog(
		"Dấu nhớ qua từng lần kết nối.",
		`<p>Working memory được ghi theo từng lượt; hồ sơ và tóm tắt phiên giúp tiếp nối cuộc trò chuyện sau.</p><ol class="memory-list expanded-memory">${memoryMarkup(current().verified && !current().deleted ? current().memories : [])}</ol><div class="dialog-actions"><button class="button" id="delete-memory" ${!current().verified || current().deleted ? "disabled" : ""}>Xóa bộ nhớ demo</button><button class="button dark" data-close-dialog>Đã hiểu</button></div>`,
	);
}
function deleteMemory() {
	const s = current();
	sessions
		.filter((item) => item.customerId === s.customerId)
		.forEach((item) => {
			item.memories = [];
			item.facts = [];
			item.deleted = true;
		});
	addMessage(
		"agent",
		"Đã xóa hồ sơ và dấu nhớ trong bản mẫu trên thiết bị. Hội thoại đang mở chỉ còn để xem trong phiên; tải lại trang sẽ khôi phục dữ liệu demo. Không có dữ liệu máy chủ nào được xử lý.",
	);
	closeDialog();
	renderSession(true);
	toast("Đã xóa bộ nhớ demo.");
}
function sendCustomer(text) {
	const s = current();
	if (s.status !== "active" || !text.trim()) return;
	addMessage("customer", text.trim());
	addMemory(
		"Ghi nhận lượt khách mới",
		"Đã ghi working event cho lượt này; không lưu nguyên văn vào hồ sơ.",
	);
	const normalized = text
		.normalize("NFD")
		.replace(/[\u0300-\u036f]/g, "")
		.replace(/đ/g, "d")
		.toLowerCase();
	if (!s.verified) {
		addMessage(
			"agent",
			"Để bảo vệ thông tin của mọi người, anh/chị vui lòng xác nhận tên đăng ký trước khi em tải hồ sơ nhé.",
		);
		renderSession(true);
		showIdentity();
		return;
	}
	if (/xoa.*(du lieu|bo nho|thong tin)/.test(normalized)) {
		renderSession(true);
		openDialog(
			"Xóa dấu nhớ của bạn?",
			'<p>Xóa hồ sơ và bộ nhớ minh họa của khách đang chọn. Không thao tác với hệ thống thật. Tải lại trang sẽ khôi phục dữ liệu mẫu.</p><div class="dialog-actions"><button class="button" data-close-dialog>Giữ lại</button><button class="button primary" id="confirm-delete-memory">Xóa dữ liệu demo</button></div>',
		);
		return;
	}
	if (/nguoi that|la ai|phai ai|tro ly/.test(normalized))
		addMessage(
			"agent",
			"Em là Nối, trợ lý AI của cửa hàng. Em hỗ trợ tra thông tin và tiếp nối ngữ cảnh của anh/chị.",
		);
	else if (/goi lai|hen lai|chieu mai/.test(normalized)) {
		renderSession(true);
		showCallback();
		return;
	} else if (/gia|con hang|san pham|may loc/.test(normalized)) {
		showQuote();
		return;
	} else if (/chot|dat hang|xac nhan don/.test(normalized)) {
		renderSession(true);
		showOrder();
		return;
	} else
		addMessage(
			"agent",
			"Em đã ghi nhận. Đây là phản hồi mẫu để thử giao diện; chưa có LLM xử lý nội dung này. Em chưa có thông tin đã xác minh để trả lời thêm và sẽ không tự suy đoán.",
		);
	renderSession(true);
}

document.addEventListener("click", (event) => {
	const button = event.target.closest("button");
	if (!button || button.disabled) return;
	if (button.dataset.view) showView(button.dataset.view);
	if (button.dataset.session) switchSession(button.dataset.session);
	if (button.dataset.openCustomer) switchSession(button.dataset.openCustomer);
	if (button.dataset.channel) {
		channelFilter = button.dataset.channel;
		document.querySelectorAll("[data-channel]").forEach((el) => {
			const chosen = el === button;
			el.classList.toggle("selected", chosen);
			el.setAttribute("aria-pressed", chosen);
		});
		renderInbox();
	}
	if (button.dataset.memory) {
		memoryFilter = button.dataset.memory;
		document.querySelectorAll("[data-memory]").forEach((el) => {
			const chosen = el === button;
			el.classList.toggle("selected", chosen);
			el.setAttribute("aria-pressed", chosen);
		});
		renderMemory();
	}
	if (button.hasAttribute("data-close-dialog")) closeDialog();
	if (button.id === "verify-identity") showIdentity();
	if (button.id === "knowledge-quote") {
		showView("workspace");
		showQuote();
	}
	if (button.id === "confirm-order") {
		current().orderCreated = true;
		current().outcome = "chot_don";
		addMessage(
			"agent",
			"Đã tạo đơn minh họa #DEMO-028 theo thông tin khách xác nhận. Không có đơn thật được gửi đi.",
			"order.create",
		);
		addMemory(
			"Khách xác nhận đơn mẫu",
			"Đơn DEMO-028, lấy nguyên tổng và biến thể từ tool fixture.",
		);
		closeDialog();
		renderSession(true);
	}
	if (button.id === "delete-memory")
		openDialog(
			"Xóa dấu nhớ của bạn?",
			'<p>Chỉ xóa bộ nhớ minh họa của khách đang chọn. Tải lại trang sẽ khôi phục dữ liệu mẫu.</p><div class="dialog-actions"><button class="button" data-close-dialog>Giữ lại</button><button class="button primary" id="confirm-delete-memory">Xóa dữ liệu demo</button></div>',
		);
	if (button.id === "confirm-delete-memory") deleteMemory();
	if (button.dataset.sampleTranscript) {
		const audio = current().messages.find(
			(m) => m.id === button.dataset.sampleTranscript,
		);
		audio.used = true;
		sendCustomer(
			"Mình muốn tìm máy lọc không khí cho phòng ngủ. [Bản chép mẫu, không trích từ file âm thanh]",
		);
	}
	if (button.dataset.reconnect) {
		const previous = current();
		const next = {
			...previous,
			id: `NT-${String(newSequence++).padStart(3, "0")}`,
			channel: previous.channel === "zalo_oa" ? "hotline" : "zalo_oa",
			visits: previous.visits + 1,
			status: "active",
			quoted: false,
			orderCreated: false,
			outcome: undefined,
			messages: [],
			memories: previous.memories.map((m) => ({ ...m })),
			facts: previous.facts.map((f) => [...f]),
			preview: "Khách quay lại · Cuộc trò chuyện mới",
		};
		sessions.unshift(next);
		selectedId = next.id;
		addMessage(
			"agent",
			previous.deleted
				? "Em là Nối, trợ lý AI. Hiện chưa có bộ nhớ của phiên trước. Em có thể hỗ trợ gì cho anh/chị?"
				: "Em là Nối, trợ lý AI. Anh/chị muốn tiếp nối nhu cầu lần trước đúng không ạ?",
		);
		closeDialog();
		renderSession();
	}
});
$("#close-dialog").addEventListener("click", closeDialog);
$("#action-dialog").addEventListener("click", (event) => {
	if (event.target === $("#action-dialog")) {
		const rect = event.target.getBoundingClientRect();
		if (
			event.clientX < rect.left ||
			event.clientX > rect.right ||
			event.clientY < rect.top ||
			event.clientY > rect.bottom
		)
			closeDialog();
	}
});
$("#inbox-search").addEventListener("input", renderInbox);
$("#message-form").addEventListener("submit", (event) => {
	event.preventDefault();
	const input = $("#message-input");
	sendCustomer(input.value);
	input.value = "";
});
$("#message-input").addEventListener("keydown", (event) => {
	if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
		event.preventDefault();
		$("#message-form").requestSubmit();
	}
});
document.addEventListener("keydown", (event) => {
	if (
		event.key === "/" &&
		!["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName) &&
		!$("#action-dialog").open
	) {
		event.preventDefault();
		showView("workspace");
		$("#inbox-search").focus();
	}
});
$("#use-suggestion").addEventListener("click", () => {
	if (!current().verified) showIdentity();
	else if (current().channel === "hotline") showCallback();
	else if (current().quoted) showOrder();
	else showQuote();
});
$("#callback-button").addEventListener("click", showCallback);
$("#handoff-button").addEventListener("click", showHandoff);
$("#memory-expand").addEventListener("click", showMemory);
$("#memory-tour").addEventListener("click", showMemory);
$("#end-button").addEventListener("click", () => {
	openDialog(
		"Khép phiên. Giữ mạch chuyện.",
		`<p>Chọn kết quả để lưu tóm tắt phiên minh họa. Không tạo lịch, đơn hay chuyển máy bằng thao tác này.</p><form id="end-form"><label>Kết quả phiên<select name="outcome" required><option value="">Chọn kết quả</option>${[
			["hen_goi_lai", "Hẹn gọi lại"],
			["chot_don", "Chốt đơn"],
			["chuyen_may", "Chuyển máy"],
			["tu_choi", "Từ chối / chưa tiếp tục"],
		]
			.filter(([value]) => value === "tu_choi" || current().outcome === value)
			.map(([value, label]) => `<option value="${value}">${label}</option>`)
			.join(
				"",
			)}</select></label><div class="dialog-actions"><button class="button" type="button" data-close-dialog>Tiếp tục phiên</button><button class="button primary" type="submit">Lưu & kết thúc</button></div></form>`,
	);
});
$("#new-session").addEventListener("click", () => {
	openDialog(
		"Một kết nối mới.",
		`<p>Chọn một tình huống M1 để thử. Toàn bộ dữ liệu chỉ tồn tại trong tab này.</p><div class="dialog-choices"><button data-reconnect="true" ${!current().verified ? "disabled" : ""}>Khách hiện tại quay lại qua kênh khác<small>Tạo phiên mới · Giữ bộ nhớ đã được xác nhận</small></button><button id="new-customer-demo">Khách mới hoàn toàn<small>Bắt đầu trống · Không nạp bộ nhớ của người khác</small></button></div>`,
	);
});
document.addEventListener("click", (event) => {
	if (!event.target.closest("#new-customer-demo")) return;
	const s = {
		id: `NT-${String(newSequence++).padStart(3, "0")}`,
		customerId: `demo-new-${newSequence}`,
		name: "Khách demo mới",
		initials: "K",
		tone: "blue",
		channel: "hotline",
		contact: "Chưa có liên hệ",
		visits: 1,
		status: "active",
		verified: true,
		facts: [],
		messages: [],
		memories: [],
		preview: "Một kết nối mới",
	};
	sessions.unshift(s);
	selectedId = s.id;
	addMessage(
		"agent",
		"Xin chào, em là Nối, trợ lý AI. Em có thể giúp gì cho anh/chị hôm nay?",
	);
	closeDialog();
	channelFilter = "all";
	document.querySelector('[data-channel="all"]').click();
	$("#inbox-search").value = "";
	renderSession();
});
const showHelp = () =>
	openDialog(
		"Rất vui được kết nối.",
		'<p>Nối là concept giao diện cho Harness Agent Call Center M1. Đây là bản mẫu tương tác, không kết nối backend.</p><div class="data-rows"><div class="data-row"><span>01 · Thử hội thoại</span><strong>Nhập lời khách hoặc dùng gợi ý</strong></div><div class="data-row"><span>02 · Thử an toàn</span><strong>Chọn Số dùng chung · Tên demo: Lan</strong></div><div class="data-row"><span>03 · Thử bộ nhớ</span><strong>Kết thúc → tạo phiên quay lại</strong></div><div class="data-row"><span>04 · Thử audio</span><strong>Tải file → phát → bản chép mẫu</strong></div></div><div class="dialog-notice">Không gửi tin nhắn, file hoặc dữ liệu tới server. Google Fonts là tài nguyên mạng duy nhất. Tải lại trang để đặt lại dữ liệu demo.</div><div class="dialog-actions"><button class="button dark" data-close-dialog>Bắt đầu khám phá</button></div>',
	);
$("#help-button").addEventListener("click", showHelp);
$("#about-button").addEventListener("click", showHelp);
document.addEventListener("submit", (event) => {
	const form = event.target;
	if (form.id === "message-form") return;
	event.preventDefault();
	const data = new FormData(form);
	if (form.id === "identity-form") {
		if (String(data.get("name")).trim().toLocaleLowerCase("vi") !== "lan") {
			$("#identity-error").textContent =
				"Chưa khớp tên trong dữ liệu demo. Thử tên Lan.";
			return;
		}
		const s = current();
		s.verified = true;
		s.name = "Lan";
		s.initials = "L";
		s.contact = "Liên hệ dùng chung · Đã xác nhận";
		s.facts = [["shield", "Danh tính", "Đã xác nhận tên đăng ký"]];
		addMessage(
			"agent",
			"Cảm ơn chị Lan. Em đã xác nhận đúng hồ sơ và có thể tiếp tục hỗ trợ chị.",
		);
		addMemory(
			"Xác nhận đúng khách hàng",
			"Chỉ nạp hồ sơ sau khi tên đăng ký khớp.",
		);
		closeDialog();
		renderSession(true);
	}
	if (form.id === "callback-form") {
		const slot = toolFixtures.callbacks.find(
			(item) => item.value === data.get("slot"),
		);
		if (!slot) return;
		current().outcome = "hen_goi_lai";
		addMessage(
			"agent",
			`Lịch gọi lại minh họa: ${slot.label} (giờ Việt Nam). Chưa có lịch thật được đặt.`,
			"schedule.callback",
		);
		addMemory("Đã xác nhận lịch gọi lại mẫu", slot.label);
		closeDialog();
		renderSession(true);
	}
	if (form.id === "handoff-form") {
		current().status = "handoff";
		current().outcome = "chuyen_may";
		addMessage("system", "Đã bàn giao ngữ cảnh minh họa cho chuyên viên.");
		addMessage(
			"agent",
			`Lý do: ${data.get("reason")}. Brief: ${data.get("brief")}`,
			"handoff.transfer",
		);
		addMemory(
			"Bàn giao ngữ cảnh cho chuyên viên",
			"Brief được mask trước khi hiển thị.",
		);
		closeDialog();
		renderSession(true);
		toast("Đã chuyển tiếp mô phỏng. Không kết nối tổng đài thật.");
	}
	if (form.id === "end-form") {
		current().status = "ended";
		current().outcome = data.get("outcome");
		addMemory(
			"Khép phiên · Lưu episodic",
			`Kết quả: ${data.get("outcome")}. Sẵn sàng tiếp nối ở phiên sau.`,
			"episodic",
		);
		addMessage(
			"system",
			"Cuộc trò chuyện đã kết thúc · Tóm tắt phiên đã lưu trong bản mẫu.",
		);
		closeDialog();
		renderSession(true);
	}
});
$("#upload-button").addEventListener("click", () => $("#audio-input").click());
$("#audio-input").addEventListener("change", (event) => {
	const file = event.target.files[0];
	event.target.value = "";
	if (!file || current().status !== "active") return;
	if (
		!(
			file.type.startsWith("audio/") ||
			/\.(mp3|wav|m4a|ogg|flac)$/i.test(file.name)
		)
	)
		return toast("Chọn file âm thanh MP3, WAV, M4A, OGG hoặc FLAC.");
	if (file.size > 25 * 1024 * 1024)
		return toast("File quá lớn. Vui lòng chọn bản ghi dưới 25 MB.");
	current().messages.push({
		role: "audio",
		name: mask(file.name),
		url: URL.createObjectURL(file),
		id: crypto.randomUUID(),
		used: false,
	});
	renderSession(true);
	toast(
		"Audio chỉ phát trên thiết bị. Dùng bản chép mẫu để thử luồng; chưa chạy ASR.",
	);
});
window.addEventListener("pagehide", () => {
	sessions.forEach((s) =>
		s.messages
			.filter((m) => m.role === "audio")
			.forEach((m) => URL.revokeObjectURL(m.url)),
	);
});
hydrateIcons();
renderSession(true);
