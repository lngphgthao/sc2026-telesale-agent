from typing import Annotated, Any, Dict, List, Optional, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    # Conversation
    messages: Annotated[List[BaseMessage], add_messages]

    # Customer identity and CRM context
    customer_id: Optional[str]
    customer_info: Optional[Dict[str, Any]]
    # Ask-for-identity flow when CRM cannot resolve the caller.
    # needs_identity=True means the turn must pause to collect name+phone.
    needs_identity: bool
    identity_attempts: int
    # Which required identity slots are still missing (subset of phone/name).
    missing_identity_fields: Optional[List[str]]
    # Original Turn-1 request kept while asking for identity.
    pending_need: Optional[str]
    # Explicit identity resolution status: needs_input | invalid_input |
    # not_found | ambiguous | resolved | system_error
    identity_status: Optional[str]

    # Session continuity
    call_brief: Optional[Dict[str, Any]]
    call_brief_latency_ms: Optional[int]
    # Prior-session facts retained only for evidence-based trace labeling.
    facts_available_for_trace: Dict[str, Any]
    session_id: str
    session_started_at: str
    session_ended: bool
    session_outcome: Optional[str]
    turn_id: str
    turn_number: int
    finalized: bool
    already_finalized: bool
    empty_session: bool
    profile_facts_written: List[str]
    persistence_warning: Optional[str]

    # Safety
    input_valid: bool
    input_handled: bool
    intake_action: Optional[str]
    reply_source: Optional[str]
    output_valid: bool
    output_review_method: Optional[str]
    guardrail_feedback: Optional[str]
    lookup_questions: List[Dict[str, Any]]
    lookup_repair_used: bool
    lookup_repair_pending: bool
    # A guardrail rejection is repaired by rewriting the reply from existing evidence,
    # not by planning (and calling tools) again.
    repair_only: bool
    # Deterministic lookups done before the planner (prefetch node) for this turn.
    prefetched_skus: List[str]
    unanswered_lookup_questions: List[Dict[str, Any]]
    intake_normalized: str
    # Planner Dispatcher decision (shadow mode: recorded, not acted on).
    planner_route: Optional[str]
    planner_route_reason: Optional[str]
    planner_switched: bool
    # How the customer produced this turn: "asr_transcript" for speech recognised by ASR, else typed text.
    input_mode: Optional[str]

    # Control flow
    is_handoff: bool
    handoff_reason: Optional[str]
    handoff_state: Optional[Dict[str, Any]]
    retry_count: int
    current_call_context: Dict[str, Any]
    historical_call_brief: Optional[Dict[str, Any]]
    tool_validation_errors: List[Dict[str, Any]]
    answer_segments: List[str]
    answer_block_errors: List[str]
    tool_evidence: List[Dict[str, Any]]
