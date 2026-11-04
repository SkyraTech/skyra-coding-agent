import { test, expect } from "@playwright/test";

test('owner can review and retain a32-file connection without dropping protected context', async ({page}) => {
  await page.goto('/?preview=1&largeContext=1');
  await page.getByRole("button", {name: "Settings", exact: false}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page.getByRole('button', {name:'Configure coding access',exact:true}).click();
  await expect(page.getByRole('dialog')).toContainText('32/32 files');
  await expect(page.getByRole('dialog').getByRole('checkbox', {name:/src\/file-/})).toHaveCount(32);
  await expect(page.getByRole('checkbox', {name:'src/file-30.ts · protected',exact:true})).toBeChecked();
  await expect(page.getByRole('checkbox', {name:'src/file-30.ts · protected',exact:true})).toBeDisabled();
  await page.getByRole('button', {name:'Review connection',exact:true}).click();
  await page.getByRole('checkbox', {name:/I approve sending/}).check();
  await page.getByRole('button', {name:'Approve scoped connection',exact:true}).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await expect(page.getByRole("button",{name:"Select model",exact:false})).toHaveAttribute("data-value",'owner-connection');
});

test("owner reviews exact context and consents before creating a bounded connection", async ({
  page,
}) => {
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Settings", exact: false}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page.getByRole("button", { name: "Configure coding access" }).click();
  await expect(page.getByLabel("Protected test profile")).toHaveValue(
    "protected-tests",
  );
  await expect(
    page.getByRole("checkbox", { name: /tests\/runner.test.ts/ }),
  ).toBeChecked();
  await expect(
    page.getByRole("checkbox", { name: /tests\/runner.test.ts/ }),
  ).toBeDisabled();
  await page.getByLabel("Total model-call budget").fill("3");
  await page
    .getByRole("button", { name: "Review connection", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Approve scoped connection" }),
  ).toBeDisabled();
  await page
    .getByText("Inspect files, hashes, provider and protected command")
    .click();
  await expect(page.locator(".setup-plan")).toContainText(
    '"starts_work": false',
  );
  await page.getByRole("checkbox", { name: /I approve sending/ }).check();
  await page.getByRole("button", { name: "Approve scoped connection" }).click();
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await expect(page.getByRole("button",{name:"Select model",exact:false})).toHaveAttribute("data-value",
    "owner-connection",
  );
  expect(
    await page.evaluate(() =>
      localStorage.getItem("skyra-code.owner-setup.v1:project"),
    ),
  ).toBeNull();
});

test("changing scope invalidates review and read-only projects cannot grant execution", async ({
  page,
}) => {
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Settings", exact: false}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page.getByRole("button", { name: "Configure coding access" }).click();
  await page
    .getByRole("button", { name: "Review connection", exact: true })
    .click();
  await page.getByLabel("Total model-call budget").fill("4");
  await expect(
    page.getByRole("button", { name: "Approve scoped connection" }),
  ).not.toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button",{name:"Switch project",exact:true}).click();
  await page.getByRole("button", { name: /Internal product lab/ }).click();
  await page.getByRole("button", {name: "Settings", exact: false}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page.getByRole("button", { name: "Configure coding access" }).click();
  await expect(page.getByRole("dialog")).toContainText("Host setup required");
  await expect(
    page.getByRole("button", { name: "Review connection", exact: true }),
  ).not.toBeVisible();
});

test("corrupt owner approval journal is preserved and blocks replacement", async ({
  page,
}) => {
  await page.addInitScript(() =>
    localStorage.setItem("skyra-code.owner-setup.v1:project", "broken"),
  );
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Settings", exact: false}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page.getByRole("button", { name: "Configure coding access" }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Saved owner approval is invalid",
  );
  await expect(
    page.getByRole("button", { name: "Review connection", exact: true }),
  ).toBeDisabled();
  expect(
    await page.evaluate(() =>
      localStorage.getItem("skyra-code.owner-setup.v1:project"),
    ),
  ).toBe("broken");
});

test("an unconfirmed saved approval can be durably withdrawn before reviewing a new scope", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skyra-code.owner-setup.v1:project", JSON.stringify({
    requestId: "pending-owner-approval", input: { total_calls: 2, expires: 2000000000, template: { resource: "workspace:e2e" } },
    review: { sha256: "b".repeat(64), plan: { schema_version: 1, project_id: "project", starts_work: false, changes_policy: false, credential: "current-owner-controller" } },
  })));
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Settings", exact: false}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page.getByRole("button", { name: "Configure coding access" }).click();
  await expect(page.getByRole("dialog")).toContainText("saved approval needs reconciliation");
  await page.getByRole("button", { name: "Withdraw unconfirmed approval / recover connection" }).click();
  await expect(page.getByRole("button", { name: "Review connection", exact: true })).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem("skyra-code.owner-setup.v1:project"))).toBeNull();
});
