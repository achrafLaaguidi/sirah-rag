import test from "node:test";
import assert from "node:assert/strict";
import {ApiError,chatWithRecovery} from "../src/api.mjs";

test("a vanished conversation is retried as a new one", async () => {
  const sent = [];
  const api = {chat: async p => { sent.push(p.conversation_id); if (p.conversation_id) throw new ApiError("gone", 404); return {ok: true}; }};
  assert.deepEqual(await chatWithRecovery(api, {conversation_id: "old"}), {ok: true});
  assert.deepEqual(sent, ["old", null]);
});

test("other failures are not retried", async () => {
  let calls = 0;
  const api = {chat: async () => { calls++; throw new ApiError("down", 503); }};
  await assert.rejects(chatWithRecovery(api, {conversation_id: "old"}));
  assert.equal(calls, 1);
});
