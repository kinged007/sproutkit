import assert from "node:assert/strict";
import { test } from "node:test";

import type { Message } from "../types";
import { mergeThread, unionThread } from "./thread.ts";

const row = (n: number, id = `m${n}`) =>
  ({ id, created_at: new Date(Date.UTC(2026, 0, 1, 0, 0, n)).toISOString() }) as Message;
const ids = (rows: Message[]) => rows.map((m) => m.id);

test("a refetch keeps older messages that dropped out of the newest page", () => {
  assert.deepEqual(ids(mergeThread([row(3), row(2), row(1)], [row(4), row(3), row(2)])), ["m4", "m3", "m2", "m1"]);
});

test("a live message missing from the fetched page is kept", () => {
  assert.deepEqual(ids(mergeThread([row(3), row(2), row(1)], [row(2), row(1)])), ["m3", "m2", "m1"]);
});

test("a page that does not reach the held messages replaces them", () => {
  // m9 arrived live before the refetch; 3..6 were missed.
  assert.deepEqual(ids(mergeThread([row(9), row(2), row(1)], [row(9), row(8), row(7)])), ["m9", "m8", "m7"]);
});

test("a removed optimistic row does not come back", () => {
  const pending = row(3, "optimistic-1");
  assert.deepEqual(ids(mergeThread([pending, row(2), row(1)], [row(2), row(1)])), ["m2", "m1"]);
});

test("an older page is added after the held messages, without duplicates", () => {
  assert.deepEqual(ids(unionThread([row(4), row(3)], [row(3), row(2), row(1)])), ["m4", "m3", "m2", "m1"]);
});

test("messages with the same time are ordered by id, newest first", () => {
  assert.deepEqual(ids(unionThread([row(1, "c")], [row(1, "b"), row(1, "a")])), ["c", "b", "a"]);
  assert.deepEqual(ids(unionThread([row(1, "b")], [row(1, "c"), row(1, "a")])), ["c", "b", "a"]);
});

test("an older page keeps the message being sent", () => {
  assert.deepEqual(ids(unionThread([row(3, "optimistic-1"), row(2)], [row(1)])), ["optimistic-1", "m2", "m1"]);
});

test("replacing the held messages keeps the message being sent", () => {
  assert.deepEqual(ids(mergeThread([row(9, "optimistic-1"), row(2)], [row(8), row(7)])), ["optimistic-1", "m8", "m7"]);
});
