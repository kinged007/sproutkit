import type { Page, WebSocketRoute } from "playwright/test";
import { expect } from "playwright/test";

import { test } from "./fixtures";
import { mockApi } from "./mock-api";

const CONVERSATION = {
  id: "conv-1",
  workspace_id: "ws-1",
  title: "Release plan",
  created_by_user_id: "user-1",
  last_message_at: "2026-01-02T10:00:00Z",
  last_message_preview: "latest",
  unread_count: 0,
  is_archived: false,
  participants: [],
  created_at: "2026-01-01T09:00:00Z",
  updated_at: "2026-01-02T10:00:00Z",
};

const message = (n: number) => ({
  id: `msg-${String(n).padStart(4, "0")}`,
  conversation_id: "conv-1",
  sender_type: "user",
  sender_id: "user-2",
  sender_name: "Sam",
  body: `note ${n}.`,
  created_at: new Date(Date.UTC(2026, 0, 2, 0, 0, n)).toISOString(),
});

/** The messages route: oldest first unless `_order=desc`, capped at 100 a page. */
async function mockThread(page: Page, rows: ReturnType<typeof message>[]) {
  await page.route("**/api/v1/conversations/conv-1/messages**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    const ordered = params.get("_order") === "desc" ? [...rows].reverse() : rows;
    const start = Number(params.get("_start") ?? 0);
    const end = Number(params.get("_end") ?? params.get("limit") ?? 10);
    return route.fulfill({
      headers: { "x-total-count": String(rows.length) },
      json: ordered.slice(start, Math.min(end, start + 100)),
    });
  });
}

/** The live gateway: accepts every socket the app opens. */
async function mockGateway(page: Page) {
  const sockets: WebSocketRoute[] = [];
  await page.routeWebSocket(/\/api\/v1\/ws/, (ws) => {
    ws.onMessage((raw) => {
      if ((JSON.parse(String(raw)) as { type: string }).type !== "auth") return;
      sockets.push(ws);
      ws.send(JSON.stringify({ event: "connected", data: {} }));
    });
  });
  const latest = () => sockets[sockets.length - 1];
  return {
    sockets,
    drop: () => latest().close({ code: 4000 }),
    push: (row: ReturnType<typeof message>) =>
      latest().send(
        JSON.stringify({ event: "message.created", data: { ...row, message_id: row.id, workspace_id: "ws-1" } }),
      ),
  };
}

const rows = (count: number) => Array.from({ length: count }, (_, i) => message(i + 1));

async function openThread(page: Page) {
  await page.goto("/inbox");
  await page.getByRole("button", { name: /Release plan/ }).click();
  return page.getByTestId("thread-messages");
}

const olderButton = (page: Page) => page.getByRole("button", { name: "Load older messages" });

test.describe("inbox thread paging", () => {
  test("opens on the newest messages and loads the older ones on request", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { conversations: [CONVERSATION] } });
    await mockThread(page, rows(250));
    const thread = await openThread(page);

    await expect(thread.getByText("note 250.", { exact: true })).toBeInViewport();
    await expect(thread.getByText("note 151.", { exact: true })).toHaveCount(1);
    await expect(thread.getByText("note 150.", { exact: true })).toHaveCount(0);

    await olderButton(page).click();
    await expect(thread.getByText("note 51.", { exact: true })).toHaveCount(1);
    // The reader stays at the message that was at the top.
    await expect(thread.getByText("note 151.", { exact: true })).toBeInViewport();

    await olderButton(page).click();
    await expect(thread.getByText("note 1.", { exact: true })).toHaveCount(1);
    await expect(olderButton(page)).toHaveCount(0);
    await expect(thread.getByText(/^note \d+\.$/)).toHaveCount(250);
  });

  test("a reconnect keeps loaded and live messages", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { conversations: [CONVERSATION] } });
    const messages = rows(150);
    await mockThread(page, messages);
    const gateway = await mockGateway(page);
    const thread = await openThread(page);
    await olderButton(page).click();
    await expect(thread.getByText("note 1.", { exact: true })).toHaveCount(1);
    await expect.poll(() => gateway.sockets.length).toBeGreaterThan(0);

    messages.push(message(151));
    gateway.push(message(151));
    await expect(thread.getByText("note 151.", { exact: true })).toBeVisible();

    const before = gateway.sockets.length;
    messages.push(message(152));
    await gateway.drop();
    await expect.poll(() => gateway.sockets.length).toBeGreaterThan(before);

    await expect(thread.getByText("note 152.", { exact: true })).toBeVisible();
    await expect(thread.getByText(/^note \d+\.$/)).toHaveCount(152);
    await expect(olderButton(page)).toHaveCount(0);
  });

  test("a sent message appears once, below the loaded ones", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { conversations: [CONVERSATION] } });
    const messages = rows(150);
    await mockThread(page, messages);
    await page.route("**/api/v1/conversations/conv-1/messages", (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      messages.push(message(151));
      return route.fulfill({ status: 201, json: { ...message(151), sender_id: "user-1" } });
    });
    const thread = await openThread(page);
    await olderButton(page).click();
    await expect(thread.getByText("note 1.", { exact: true })).toHaveCount(1);

    await page.locator(".ProseMirror").fill("note 151.");
    await page.getByRole("button", { name: "Send" }).click();

    await expect(thread.getByText("note 151.", { exact: true })).toBeInViewport();
    await expect(thread.getByText(/^note \d+\.$/)).toHaveCount(151);
  });

  test("loading older messages keeps the message being sent", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { conversations: [CONVERSATION] } });
    await mockThread(page, rows(150));
    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/api/v1/conversations/conv-1/messages", async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      await held;
      return route.fulfill({ status: 201, json: { ...message(151), sender_id: "user-1" } });
    });
    const thread = await openThread(page);
    await page.locator(".ProseMirror").fill("note 151.");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(thread.getByText("note 151.", { exact: true })).toHaveCount(1);

    await olderButton(page).click();
    await expect(thread.getByText("note 1.", { exact: true })).toHaveCount(1);
    await expect(thread.getByText("note 151.", { exact: true })).toHaveCount(1);
    release();
    await expect(thread.getByText(/^note \d+\.$/)).toHaveCount(151);
  });

  // No gateway: the socket never connects, so nothing tells the client about new rows.
  test("loading older messages still advances when the thread has fallen behind", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { conversations: [CONVERSATION] } });
    const messages = rows(150);
    await mockThread(page, messages);
    const thread = await openThread(page);
    await expect(thread.getByText("note 150.", { exact: true })).toHaveCount(1);
    messages.push(...rows(300).slice(150));

    await olderButton(page).click();
    await expect(thread.getByText("note 300.", { exact: true })).toHaveCount(1);
    await expect(thread.getByText(/^note \d+\.$/)).toHaveCount(100);
    await olderButton(page).click();
    await expect(thread.getByText(/^note \d+\.$/)).toHaveCount(200);
    await olderButton(page).click();
    await expect(thread.getByText(/^note \d+\.$/)).toHaveCount(300);
    await expect(olderButton(page)).toHaveCount(0);
  });

  test("focus moves to the thread when the last older page removes the button", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { conversations: [CONVERSATION] } });
    await mockThread(page, rows(150));
    const thread = await openThread(page);

    await olderButton(page).press("Enter");

    await expect(olderButton(page)).toHaveCount(0);
    await expect(thread).toBeFocused();
  });

  test("a failed load of older messages says so and can be retried", async ({ page }) => {
    await mockApi(page, { signedIn: true, lists: { conversations: [CONVERSATION] } });
    await mockThread(page, rows(150));
    let fail = true;
    await page.route(/conversations\/conv-1\/messages\?.*_start=100/, (route) =>
      fail ? route.fulfill({ status: 500, json: { detail: "Boom" } }) : route.fallback(),
    );
    const thread = await openThread(page);

    await olderButton(page).click();
    await expect(thread.getByRole("alert")).toHaveText("Could not load older messages.");
    fail = false;
    await olderButton(page).click();
    await expect(thread.getByText("note 1.", { exact: true })).toHaveCount(1);
  });
});
