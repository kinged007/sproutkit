import { expect, type Page } from "playwright/test";

import { test } from "./fixtures";
import { IDENTITY, mockApi } from "./mock-api";

const asRole = (permissions: string[]) => ({
  ...IDENTITY,
  permissions: [],
  workspaces: [{ id: "ws-1", name: "Acme Corp", slug: "acme-corp", role: "member", permissions }],
});

async function openDashboard(page: Page, permissions: string[]) {
  await mockApi(page, { signedIn: true, identity: asRole(permissions) });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Acme Corp", level: 1 })).toBeVisible();
  // An absent card proves nothing until the permission checks have resolved.
  await page.waitForLoadState("networkidle");
}

const members = (page: Page) => page.getByRole("heading", { name: "Members", level: 2 });
const viewMembers = (page: Page) => page.getByRole("button", { name: "View Members" });
const openInbox = (page: Page) => page.getByRole("button", { name: "Open Inbox" });

test("a member without member:read gets the Inbox card and no Members card", async ({ page }) => {
  await openDashboard(page, ["workspace:read"]);

  await expect(openInbox(page)).toBeVisible();
  await expect(members(page)).toHaveCount(0);
  await expect(viewMembers(page)).toHaveCount(0);
});

test("a member with member:read gets both cards", async ({ page }) => {
  await openDashboard(page, ["workspace:read", "member:read"]);

  await expect(members(page)).toBeVisible();
  await expect(viewMembers(page)).toBeVisible();
  await expect(openInbox(page)).toBeVisible();
});
