/** Join the QA agent's customer-facing answer with a follow-up in one chat bubble. */
export function joinQaAndFinalReply(qaAnswer?: string | null, finalReply?: string | null) {
	const qa = qaAnswer?.trim();
	const final = finalReply?.trim();
	if (!qa) return final ?? "";
	if (!final || qa === final) return qa;
	return `${qa}\n\n${final}`;
}

/** Everything the assistant said in one turn, in one bubble: the waiting line, a blank line, then the answer. */
export function turnReplyText(turn: {
	ack_text?: string | null;
	qa_agent_text?: string | null;
	agent_text?: string | null;
}) {
	return joinQaAndFinalReply(turn.ack_text, joinQaAndFinalReply(turn.qa_agent_text, turn.agent_text));
}
