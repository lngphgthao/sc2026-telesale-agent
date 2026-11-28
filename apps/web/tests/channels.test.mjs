import assert from "node:assert/strict";
import test from "node:test";

import { chatMetadata } from "../src/features/authentication/portal/channels.ts";

test("guest metadata does not treat the Guest label as a customer name", () => {
	assert.deepEqual(chatMetadata({ channel: "Guest", identity: "", name: "Guest" }), {});
});

test("signed-in metadata retains the supplied name and channel identity", () => {
	assert.deepEqual(
		chatMetadata({ channel: "Zalo", identity: "zalo_linh", name: "Linh" }),
		{ name: "Linh", zalo_id: "zalo_linh" },
	);
});
