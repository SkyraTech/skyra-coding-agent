import { test, expect } from "@playwright/test";

test("explicit source and protected test selection is reviewed before snapshot preparation", async ({
  page,
}) => {
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Settings", exact: false}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page
    .getByRole("button", { name: "Prepare source and tests", exact: true })
    .click();
  await page
    .getByLabel("Selected source and test paths", { exact: true })
    .fill("src/runner.ts\ntests/runner.test.ts");
  await page
    .getByLabel("Protected test paths", { exact: true })
    .fill("tests/runner.test.ts");
  await page
    .getByRole("button", { name: "Review selected files", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Prepare isolated snapshot" }),
  ).toBeDisabled();
  await page.getByText("Inspect selected files and hashes").click();
  await expect(page.locator(".setup-plan")).toContainText(
    "tests/runner.test.ts",
  );
  await page
    .getByRole("checkbox", { name: /I reviewed this selection/ })
    .check();
  await page.getByRole("button", { name: "Prepare isolated snapshot" }).click();
  await expect(page.getByRole("dialog")).toContainText("Preparation: prepared");
  await expect(page.getByRole("dialog")).toContainText(
    "Execution remains disabled",
  );
  await expect(page.getByRole("dialog")).toContainText("Saved preparations");
  expect(
    await page.evaluate(() =>
      localStorage.getItem("skyra-code.source-setup.v1:project"),
    ),
  ).toBeNull();
});

test("changing paths invalidates source review and malformed journals block replacement", async ({
  page,
}) => {
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Settings", exact: false}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page
    .getByRole("button", { name: "Prepare source and tests", exact: true })
    .click();
  await page
    .getByLabel("Selected source and test paths", { exact: true })
    .fill("a.ts\ntest.ts");
  await page
    .getByLabel("Protected test paths", { exact: true })
    .fill("test.ts");
  await page
    .getByRole("button", { name: "Review selected files", exact: true })
    .click();
  await page
    .getByLabel("Selected source and test paths", { exact: true })
    .fill("other.ts\ntest.ts");
  await expect(
    page.getByRole("button", { name: "Prepare isolated snapshot" }),
  ).not.toBeVisible();
  await page.keyboard.press("Escape");
  await page.evaluate(() =>
    localStorage.setItem("skyra-code.source-setup.v1:project", "broken"),
  );
  await page.getByRole("button", {name:/Settings/}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page
    .getByRole("button", { name: "Prepare source and tests", exact: true })
    .click();
  await expect(page.getByRole("alert")).toContainText(
    "Saved source preparation is invalid",
  );
  await expect(
    page.getByRole("button", { name: "Review selected files", exact: true }),
  ).toBeDisabled();
});
