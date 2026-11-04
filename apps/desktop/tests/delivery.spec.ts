import { test, expect } from "@playwright/test";
async function completed(page: import("@playwright/test").Page, query="") {
  await page.goto("/?preview=1"+query);
  await page.getByRole("button", {name: "Inspector", exact: false}).click();
  await page.getByRole("textbox",{name:"Coding task"}).fill("Implement bounded E2E actions");
  await page.getByRole("button",{name:"Start task"}).click();
  await page.getByRole("button",{name:"Review proposed changes"}).click();
  await page.getByLabel("I reviewed the proposed changes").check();
  await page.getByRole("button",{name:"Accept proposal and run protected tests"}).click();
  await page.getByRole("tab",{name:"Overview"}).click();
  await expect(page.getByLabel("Source delivery",{exact:true})).toBeVisible();
}
test("tested changes require a separate destination and permission review",async({page})=>{
  await completed(page);
  const pane=page.getByLabel("Source delivery",{exact:true});
  const target=page.getByLabel("Source delivery target",{exact:true});
  const targetBox=await target.boundingBox(), panelBox=await page.locator(".inspector").boundingBox();
  expect(targetBox!.x+targetBox!.width).toBeLessThanOrEqual(panelBox!.x+panelBox!.width);

  await pane.getByRole("button",{name:"Review source delivery",exact:true}).click();
  await expect(pane).toContainText("C:/Skyra/e2e");
  await expect(pane).toContainText("invalidates older coding connection approvals");
  await expect(pane).toContainText("+timeout = 30_000");
  const queue=pane.getByRole("button",{name:"Queue reviewed source delivery"});
  await expect(queue).toBeDisabled();
  await pane.getByLabel("I reviewed the destination, tested changes and source-write permission.").check();
  await queue.click();
  await expect(pane.getByRole("status")).toContainText("queued");
  expect(await page.evaluate(()=>Object.keys(localStorage).filter(k=>k.startsWith("skyra-code.delivery.v1.")))).toEqual([]);
});
test("lost confirmation response reconciles the same admitted delivery",async({page})=>{
  await completed(page,"&lostdelivery=1");
  const pane=page.getByLabel("Source delivery",{exact:true});
  await pane.getByRole("button",{name:"Review source delivery",exact:true}).click();
  await pane.getByLabel("I reviewed the destination, tested changes and source-write permission.").check();
  await pane.getByRole("button",{name:"Queue reviewed source delivery"}).click();
  await expect(pane.getByRole("alert")).toContainText("Response lost");
  await expect(pane.getByRole("button",{name:"Review source delivery",exact:true})).toBeDisabled();
  await pane.getByRole("button",{name:"Reconcile delivery request"}).click();
  await expect(pane.getByRole("status")).toContainText("queued");
  await expect(pane.getByRole("button",{name:"Reconcile delivery request"})).toHaveCount(0);
});

test("a fast delivery uses the latest status instead of retaining its queue receipt",async({page})=>{
  await completed(page,"&fastdelivery=1");
  const pane=page.getByLabel("Source delivery",{exact:true});
  await pane.getByRole("button",{name:"Review source delivery",exact:true}).click();
  await pane.getByLabel("I reviewed the destination, tested changes and source-write permission.").check();
  await pane.getByRole("button",{name:"Queue reviewed source delivery"}).click();
  await expect(pane.getByRole("status")).toContainText("succeeded");
});
