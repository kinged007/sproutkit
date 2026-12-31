import type { Message } from "../types";

// The cached thread is newest first, as the API pages it.

export const OPTIMISTIC_ID_PREFIX = "optimistic-";

/** `next` wins for a message both hold; pending (optimistic) rows of `previous` are not kept. */
export function unionThread(previous: Message[], next: Message[]): Message[] {
  const ids = new Set(next.map((m) => m.id));
  const kept = previous.filter((m) => !ids.has(m.id) && !m.id.startsWith(OPTIMISTIC_ID_PREFIX));
  if (kept.length === 0) return next;
  return [...next, ...kept].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
}

/**
 * Keep what is already loaded when the newest page is fetched again. If that
 * page does not reach back to a held message, more than a page arrived in
 * between: keeping the held rows would leave a hole that "load older" skips.
 */
export function mergeThread(previous: Message[], next: Message[]): Message[] {
  const oldest = next[next.length - 1];
  return previous.some((m) => m.id === oldest?.id) ? unionThread(previous, next) : next;
}
