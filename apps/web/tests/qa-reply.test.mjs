import assert from "node:assert/strict";
import test from "node:test";
import { joinQaAndFinalReply, turnReplyText } from "../src/features/conversations/qa-reply.ts";

test("waiting line and answer share one bubble, one blank line apart", () => {
	assert.equal(
		turnReplyText({ ack_text: "Dạ, anh chờ em kiểm tra chút ạ.", agent_text: "Máy còn hàng ạ." }),
		"Dạ, anh chờ em kiểm tra chút ạ.\n\nMáy còn hàng ạ.",
	);
});

test("a QA answer identical to the reply is shown once", () => {
	assert.equal(turnReplyText({ qa_agent_text: "Giá 2.990.000đ.", agent_text: "Giá 2.990.000đ." }), "Giá 2.990.000đ.");
	assert.equal(joinQaAndFinalReply("A", "B"), "A\n\nB");
});

test("a pending turn shows only the waiting line", () => {
	assert.equal(turnReplyText({ ack_text: "Dạ, chị đợi em một chút ạ.", agent_text: null }), "Dạ, chị đợi em một chút ạ.");
	assert.equal(turnReplyText({}), "");
});
