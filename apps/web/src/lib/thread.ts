import type { Message } from "../types";

// The cached thread is newest first, as the API pages it.

export const OPTIMISTIC_ID_PREFIX = "optimistic-";

/** The API's order for `created_at` descending, ties included. */
export function newestFirst(a: Message, b: Message): number {
  return Date.parse(b.created_at) - Date.parse(a.created_at) || (a.id < b.id ? 1 : a.id > b.id ? -1 : 0);
}

/** `next` wins for a message both hold. */
export function unionThread(previous: Message[], next: Message[]): Message[] {
  const ids = new Set(next.map((m) => m.id));
  const kept = previous.filter((m) => !ids.has(m.id));
  return kept.length === 0 ? next : [...next, ...kept].sort(newestFirst);
}

/**
 * Keep what is already loaded when the newest page is fetched again. If that
 * page does not reach back to a held message, more than a page arrived in
 * between: keeping the held rows would leave a hole that "load older" skips.
 */
export function mergeThread(previous: Message[], next: Message[]): Message[] {
  const oldest = next[next.length - 1];
  if (!oldest) return next;
  const pending = previous.filter((m) => m.id.startsWith(OPTIMISTIC_ID_PREFIX));
  // A page that reaches the held rows comes from a patch or a refetch, so a
  // pending row missing from it was removed on purpose.
  return previous.some((m) => m.id === oldest.id)
    ? unionThread(previous.filter((m) => !pending.includes(m)), next)
    : unionThread(pending, next);
}
