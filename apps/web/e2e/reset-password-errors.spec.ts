import { expect } from "playwright/test";

import { test } from "./fixtures";
import { mockApi } from "./mock-api";

const REASON = "String should have at most 72 characters";

test("a 422 on reset shows a readable sentence", async ({ page }) => {
  await mockApi(page, { signedIn: false });
  await page.route("**/api/v1/auth/reset-password", (route) =>
    route.fulfill({
      status: 422,
      json: {
        detail: [{ type: "string_too_long", loc: ["body", "new_password"], msg: REASON }],
        code: "validation_error",
      },
    }),
  );

  await page.goto("/reset-password?token=abc");
  await page.getByLabel("New password").fill("a".repeat(73));
  await page.getByRole("button", { name: "Update password" }).click();

  await expect(page.getByRole("alert")).toHaveText(REASON);
});
