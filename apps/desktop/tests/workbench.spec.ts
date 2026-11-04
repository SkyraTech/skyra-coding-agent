import { test, expect } from "@playwright/test";

test('a generating proposal refreshes in the open review panel when its task becomes reviewable', async ({page}) => {
  await page.goto('/?preview=1&pendingProposal=1');
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await page.getByLabel('Coding task',{exact:true}).fill('Implement the selected feature');
  await page.getByRole('button',{name:/^Start task/}).click();
  await page.getByRole('tab',{name:'Changes',exact:true}).click();
  await expect(page.locator('.added')).toContainText('timeout = 30_000');
  await expect(page.getByRole('checkbox',{name:'I reviewed the proposed changes',exact:true})).toBeVisible();
  await expect(page.locator('.review-pane')).not.toContainText('Invalid service object');
});

test("separate workbench presents registered projects, sessions and scoped model context", async ({
  page,
}) => {
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await expect(
    page.getByRole("heading", { name: "Conversation" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Switch project", exact:true }),
  ).toContainText("Skyra E2E Suite");
  await expect(
    page.getByRole("navigation", { name: "Sessions" }),
  ).toContainText("Build the reusable Playwright runner");
  await expect(page.getByRole("button",{name:"Select model",exact:false})).toContainText(
    "fixture-model",
  );
  await expect(page.locator(".context-card")).toContainText(
    "Owner review required",
  );
  await expect(page.locator(".file-list")).toContainText("src/runner.ts");
  await expect(page.locator(".preview-banner")).toContainText("fixture data");
  await page.keyboard.press("Control+k");
  await expect(
    page.getByRole("textbox", { name: "Find project" }),
  ).toBeFocused();
  await page.getByRole("textbox", { name: "Find project" }).fill("Internal");
  await expect(
    page.getByRole("navigation", { name: "Projects" }),
  ).not.toContainText("Skyra E2E Suite");
});

test("submit, inspect exact proposal, approve protected tests and record result", async ({
  page,
}) => {
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await page
    .getByRole("textbox", { name: "Coding task" })
    .fill("Implement a bounded reusable browser runner");
  await page.getByRole("button", { name: "Start task" }).click();
  await expect(page.getByRole("status")).toContainText("Task submitted");
  await expect(page.locator(".task-card")).toContainText(
    "Proposal ready for review",
  );
  expect(
    await page.evaluate(() =>
      localStorage.getItem("skyra-code.pending.v1:session"),
    ),
  ).toBeNull();
  await page.getByRole("button", { name: "Review proposed changes" }).click();
  await expect(page.locator(".removed")).toContainText("timeout = 0");
  await expect(page.locator(".added")).toContainText("timeout = 30_000");
  const accept = page.getByRole("button", {
    name: "Accept proposal and run protected tests",
  });
  await expect(accept).toBeDisabled();
  await page
    .getByRole("checkbox", { name: "I reviewed the proposed changes" })
    .check();
  await accept.click();
  await page.getByRole("tab", { name: "Overview" }).click();
  await expect(page.locator(".task-card")).toContainText(
    "Snapshot tests passed",
  );
  await expect(
    page.getByRole("button", { name: "Cancel task", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Record status in history" }).click();
  await expect(page.getByLabel("Session transcript")).toContainText(
    "Snapshot tests passed",
  );
  await expect(page.locator(".composer-footnote")).toContainText(
    "does not promote source",
  );
});

test("restored pending intent reuses its original identity instead of silently creating another", async ({
  page,
}) => {
  await page.addInitScript(() =>
    localStorage.setItem(
      "skyra-code.pending.v1:session",
      JSON.stringify({
        connection: "connection",
        goal: "Resume bounded runner work",
        requestId: "persisted-before-restart",
      }),
    ),
  );
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await expect(page.getByRole("textbox", { name: "Coding task" })).toHaveValue(
    "Resume bounded runner work",
  );
  await expect(
    page.getByRole("textbox", { name: "Coding task" }),
  ).toBeDisabled();
  await expect(page.locator(".pending-note").first()).toContainText(
    "persisted",
  );
  await page
    .getByRole("button", { name: "Reconcile / retry same request" })
    .click();
  await expect(page.getByRole("status")).toContainText("Task submitted");
  await expect(page.locator(".task-card")).toContainText("Proposal ready");
});

test("malformed pending journal blocks admission instead of overwriting an unknown request", async ({
  page,
}) => {
  await page.addInitScript(() =>
    localStorage.setItem("skyra-code.pending.v1:session", "{broken"),
  );
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await expect(page.getByRole("alert")).toContainText(
    "saved request cannot be read",
  );
  await page.getByRole("textbox", { name: "Coding task" }).fill("Another task");
  await expect(page.getByRole("button", { name: "Start task" })).toBeDisabled();
});

test("ordinary browser does not connect or pretend to have credentials", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await expect(
    page.getByRole("heading", { name: "Connect the native workbench" }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Start task" })).toHaveCount(0);
  await expect(page.locator(".preview-banner")).toHaveCount(0);
});

test("review layout fits desktop and compact windows with a collapsible inspector", async ({
  page,
}) => {
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await expect(
    page.getByRole("textbox", { name: "Coding task" }),
  ).toBeVisible();
  await page.screenshot({
    path: "../../.runtime/review/workbench-wide.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 1000, height: 760 });
  await expect(
    page.getByRole("textbox", { name: "Coding task" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.getByRole("button", { name: "Close details panel", exact: true }).click();
  await expect(page.getByRole("tab", { name: "Overview" })).toHaveCount(0);
  await page.screenshot({
    path: "../../.runtime/review/workbench-compact.png",
    fullPage: true,
  });
});

test("a pending intent can be durably withdrawn before editing the next goal", async ({
  page,
}) => {
  await page.addInitScript(() =>
    localStorage.setItem(
      "skyra-code.pending.v1:session",
      JSON.stringify({
        connection: "connection",
        goal: "Uncertain prior goal",
        requestId: "original-uncertain-id",
      }),
    ),
  );
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await page
    .getByRole("button", {
      name: "Withdraw unsent request / recover existing task",
    })
    .click();
  await expect(page.getByRole("status")).toContainText(
    "unsent intent is sealed",
  );
  await expect(
    page.getByRole("textbox", { name: "Coding task" }),
  ).toBeEnabled();
  expect(
    await page.evaluate(() =>
      localStorage.getItem("skyra-code.pending.v1:session"),
    ),
  ).toBeNull();
  await expect(page.getByLabel("Session transcript")).toContainText(
    "Unsent request withdrawn",
  );
});

test("switching project clears the prior session, connection and conversation", async ({
  page,
}) => {
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await expect(page.getByLabel("Session transcript")).toContainText(
    "reusable Playwright runner",
  );
  await page.getByRole("button",{name:"Switch project",exact:true}).click();
  await page.getByRole("button", { name: /Internal product lab/ }).click();
  await expect(page.locator(".breadcrumb")).toContainText(
    "Internal product lab",
  );
  await expect(page.getByLabel("Session transcript")).not.toContainText(
    "reusable Playwright runner",
  );
  await expect(page.getByRole("button", { name: "Start task" })).toBeDisabled();
  await expect(page.locator(".file-list")).not.toContainText("src/runner.ts");
});

test("task controls stay in the visible workspace on compact windows", async ({
  page,
}) => {
  await page.setViewportSize({ width: 820, height: 650 });
  await page.goto("/?preview=1");

  await expect(
    page.getByRole("textbox", { name: "Coding task" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Inspector", exact: false }),
  ).toHaveAttribute("aria-pressed", "false");
  const start = page.getByRole("button", { name: "Start task" });
  const box = await start.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.y + box!.height).toBeLessThanOrEqual(622);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});
