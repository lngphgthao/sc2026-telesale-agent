// Mirrors apps/api/src/vectoriis/api/schemas.py. JSON stays snake_case.

export type Channel =
	| "hotline"
	| "chat_fanpage"
	| "zalo_oa"
	| "web_chat"
	| "telegram";
export type InputMode = "clean" | "asr_transcript" | "chat_teencode";
export type IdentityStatus =
	| "resolved"
	| "ambiguous"
	| "not_found"
	| "needs_input";
export type MemoryLayer = "working" | "profile" | "episodic" | "system";

export interface ApiErrorBody {
	error: { code: string; message: string; details?: Record<string, unknown> };
}

export interface Latency {
	ttft_ms: number | null;
	total_ms: number | null;
}

export interface CallBriefSummary {
	status: "loading" | "loaded" | "empty" | "partial" | "error";
	has_history: boolean;
	is_returning?: boolean;
	customer_name?: string | null;
	honorific?: string | null;
	current_need: string;
	recent_sessions: Array<{ date: string; summary: string; outcome: string }>;
	products_advised?: Array<{
		sku: string;
		promo_code: string | null;
		promo_still_active: boolean | null;
	}>;
	open_blockers: string[];
	open_questions: string[];
	stale_warnings?: string[];
	suggested_next_action: string;
	latency_ms?: number | null;
}

export interface CustomerSummary {
	customer_id: string;
	name: string | null;
	honorific: string | null;
	phone_masked: string | null;
}

export interface Identity {
	phone?: string | null;
	zalo_id?: string | null;
	fb_id?: string | null;
}

export interface SessionCreateRequest {
	channel: Channel;
	call_date?: string;
	identity?: Identity | null;
}

export interface SessionResponse {
	session_id: string;
	status: string | null;
	channel: string | null;
	call_date: string | null;
	started_at?: string | null;
	ended_at?: string | null;
	outcome?: string | null;
	identity_status: IdentityStatus | null;
	customer: CustomerSummary | null;
	call_brief: CallBriefSummary | null;
}

export interface Page<T> {
	data: T[];
	next_cursor: string | null;
}

export interface TurnItem {
	turn_id: string;
	turn_number: number;
	created_at: string | null;
	customer_text: string | null;
	agent_text: string | null;
	is_handoff: boolean;
	latency: Latency;
}

export type SessionOutcome =
	| "chot_don"
	| "hen_goi_lai"
	| "chuyen_may"
	| "tu_choi";

export interface SessionListItem {
	session_id: string;
	channel: string | null;
	status: string | null;
	outcome: string | null;
	call_date: string | null;
	started_at: string | null;
	ended_at: string | null;
	customer: CustomerSummary | null;
	turn_count: number;
	last_turn_at: string | null;
	last_message_preview: string | null;
	has_handoff: boolean;
}

export interface SessionStats {
	active: number;
	ended: number;
	by_outcome: Record<SessionOutcome | "other", number>;
	handoff: number;
	calls_to_close?: { customers: number; average: number | null };
	latency?: {
		samples: number;
		p50_ms: number | null;
		p95_ms: number | null;
		ttft_samples?: number;
		ttft_p50_ms?: number | null;
		ttft_p95_ms?: number | null;
	};
}

export interface TurnCreateRequest {
	turn_id: string;
	message: string;
	input_mode?: InputMode | null;
	customer_id?: string | null;
	metadata?: Record<string, unknown> | null;
}

export interface TurnResult {
	session_id: string;
	turn_id: string;
	turn_number: number | null;
	reply: string;
	is_handoff: boolean;
	handoff_reason: string | null;
	call_brief: CallBriefSummary | null;
	/** Product the conversation is about after this turn; follows the customer's interest. */
	current_product_sku?: string | null;
	latency: Latency;
}

export interface MemoryEvent {
	event_id: string;
	occurred_at: string | null;
	layer: MemoryLayer;
	kind:
		| "turn_saved"
		| "fact_set"
		| "fact_superseded"
		| "fact_deleted"
		| "episode_written"
		| "order_created"
		| "callback_scheduled"
		| "handoff_created";
	session_id: string | null;
	turn_number: number | null;
	key?: string | null;
	value?: unknown;
	previous_value?: unknown;
	conflict?: boolean;
	source_kind?: string | null;
	summary: string;
}

/** SSE frames of POST /api/sessions/{id}/turns; every payload carries ``type``. */
export type ChatStreamEvent =
	| { type: "session"; session_id: string; turn_id: string }
	| { type: "call_brief"; call_brief: CallBriefSummary | null }
	| { type: "token"; delta: string }
	// Template acknowledgement shown while tools run; it is not part of the reply.
	| { type: "ack"; text: string }
	| { type: "status"; stage: string }
	| {
			type: "tool_call";
			name: string;
			status: "success" | "error";
			duration_ms: number | null;
	  }
	| { type: "memory_event"; memory_event: MemoryEvent }
	| ({ type: "response" } & TurnResult)
	| {
			type: "error";
			error: {
				code: string;
				message: string;
				details: Record<string, unknown>;
			};
	  }
	| { type: "done" };

export interface EndSessionResult {
	session_id: string;
	status: "finalized" | "already_finalized" | "empty_session" | "failed";
	outcome: string | null;
	episode_written: boolean;
	working_events: number;
	profile_facts_written: string[];
	persistence_warning: string | null;
}

/** Liên hệ đầy đủ; chỉ ``/api/customers`` (view nhân viên) trả về, phiên/cổng khách thì không. */
export interface StaffContact {
	phone: string | null;
	zalo_id: string | null;
	fb_id: string | null;
}

export interface CustomerListItem extends CustomerSummary, StaffContact {
	region: string | null;
	status: string | null;
	linked_channels: Channel[];
	session_count: number;
	last_session_at: string | null;
}

export interface ProfileFactItem {
	key: string;
	value: unknown;
	status: string | null;
	valid_until: string | null;
	updated_at: string | null;
}

export interface CustomerResponse extends CustomerSummary, StaffContact {
	region: string | null;
	linked_channels: Channel[];
	profile_facts: ProfileFactItem[];
}

export interface Order {
	order_id: string;
	order_date: string | null;
	status: string | null;
	total_vnd: number;
	items: Array<{
		sku: string;
		variant_sku: string | null;
		quantity: number;
		unit_price_vnd: number;
		line_total_vnd: number;
		name: string | null;
	}>;
	promotions: Array<{ promo_code: string; discount_vnd: number }>;
}

export interface Callback {
	callback_id: string;
	source_session_id: string | null;
	requested_at: string | null;
	scheduled_at: string | null;
	status: string | null;
}

export interface Product {
	sku: string;
	name: string;
	category: string | null;
	brand: string | null;
	list_price_vnd: number | null;
	stock: number;
	in_stock: boolean;
	discontinued: boolean;
	successor_sku: string | null;
	warranty_months: number | null;
	variants: Array<{
		variant_sku: string;
		size: string | null;
		color: string | null;
		price_delta_vnd: number;
		stock: number;
	}>;
}

export interface ProductsPage extends Page<Product> {
	inventory_summary: {
		total_skus: number;
		low_stock: number;
		out_of_stock: number;
		low_stock_threshold: number;
	};
}

export type PromotionStatus = "active" | "upcoming" | "expired";

export interface Promotion {
	promo_code: string;
	name: string;
	type: string;
	discount_vnd: number | null;
	discount_percent: number | null;
	min_order_vnd: number | null;
	stackable: boolean;
	gift_sku: string | null;
	starts_on: string | null;
	ends_on: string | null;
	status: PromotionStatus;
	targets: Array<{
		target_type: "sku" | "category" | "all";
		target_value: string;
	}>;
}

export type PolicyStatus = "current" | "expired";

export interface PolicyItem {
	policy_id: string;
	title: string;
	visibility: "agent" | "customer" | "expired";
	status: PolicyStatus;
	effective_from: string | null;
	effective_to: string | null;
}

export interface PolicyDetail extends PolicyItem {
	content: string;
	versions: Array<{ effective_from: string; effective_to: string | null }>;
}

export interface TranscriptionResponse {
	transcription_id: string;
	text: string;
	segments: Array<{ start_ms: number; end_ms: number; text: string }>;
	duration_ms: number;
	model: string;
	processing_ms: number;
}

export type MessageRole = "user" | "assistant" | "system";

export interface Message {
	id: string;
	role: MessageRole;
	text: string;
	timestamp?: number;
	isError?: boolean;
	asr?: boolean;
	/** Blob URL of the uploaded recording; only lives for the current page. */
	audioUrl?: string;
}

export function apiErrorMessage(body: unknown, fallback: string): string {
	const error = (body as Partial<ApiErrorBody> | null)?.error;
	if (error && typeof error === "object" && typeof error.message === "string") {
		return error.message;
	}
	if (typeof error === "string") return error;
	return fallback;
}
