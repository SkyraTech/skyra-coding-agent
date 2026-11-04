import { test, expect } from "@playwright/test";
test("a prepared selection needs explicit native and worker permission review before activation", async ({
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
    .fill("app.py\ntest_app.py");
  await page
    .getByLabel("Protected test paths", { exact: true })
    .fill("test_app.py");
  await page
    .getByRole("button", { name: "Review selected files", exact: true })
    .click();
  await page
    .getByRole("checkbox", { name: /I reviewed this selection/ })
    .check();
  await page.getByRole("button", { name: "Prepare isolated snapshot" }).click();
  await expect(page.getByRole("dialog")).toContainText("Preparation: prepared");
  await page.getByRole("button", { name: "Close source preparation" }).click();
  await page.getByRole("button", {name:/Settings/}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page
    .getByRole("button", { name: "Activate runtime and tests", exact: true })
    .click();
  await expect(page.getByLabel("Trusted runtime")).toContainText(
    "python-unittest",
  );
  await page.getByRole("button", { name: "Review runtime activation" }).click();
  await expect(
    page.getByRole("button", { name: "Approve runtime and permissions" }),
  ).toBeDisabled();
  await page
    .getByText("Inspect command, runtime hash, resources and worker scope")
    .click();
  await expect(page.locator(".setup-plan")).toContainText("test_app.py");
  await page
    .getByRole("checkbox", { name: /I approve this exact test command/ })
    .check();
  await page
    .getByRole("button", { name: "Approve runtime and permissions" })
    .click();
  await expect(page.getByRole("dialog")).toContainText("Runtime active");
  await expect(page.getByRole("dialog")).toContainText("Saved activations");
  expect(
    await page.evaluate(() =>
      localStorage.getItem("skyra-code.activation.v1:project"),
    ),
  ).toBeNull();
});

test("activation without a prepared snapshot does not expose an approval button", async ({
  page,
}) => {
  await page.goto("/?preview=1");
  await page.getByRole("button", {name: "Settings", exact: false}).click();
  await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page
    .getByRole("button", { name: "Activate runtime and tests", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toContainText(
    "Prepare a fresh source/test snapshot first",
  );
  await expect(
    page.getByRole("button", { name: "Review runtime activation" }),
  ).not.toBeVisible();
});
