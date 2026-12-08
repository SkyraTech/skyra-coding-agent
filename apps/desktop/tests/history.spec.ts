import {test, expect} from '@playwright/test';

test('opens latest bounded history and prepends older pages without losing the reading anchor',async({page})=>{
  await page.goto('/?preview=1&longHistory=1');
  const history=page.getByLabel('Session transcript');
  await expect(history).toContainText('History message 65:');
  await expect(history).not.toContainText('History message 45:');
  await expect(history.locator('.message')).toHaveCount(20);
  const scroll=page.locator('.conversation-scroll');
  await expect(scroll).toHaveAttribute('aria-busy','false');
  await page.evaluate(()=>document.fonts.ready);
  expect(await scroll.evaluate(node=>node.scrollHeight-node.scrollTop-node.clientHeight)).toBeLessThan(48);

  const anchor=history.locator('[data-message-id="46"]');
  const before=await scroll.evaluate(node=>{node.scrollTop=0;return node.querySelector('[data-message-id="46"]')!.getBoundingClientRect().y;});
  await expect(history.locator('.message')).toHaveCount(40);
  const after=await anchor.boundingBox();
  expect(Math.abs(after!.y-before),JSON.stringify({before,after,scroll:await scroll.boundingBox()})).toBeLessThan(3);
  await expect(history).toContainText('History message 26:');
  await expect(scroll).toHaveAttribute('aria-busy','false');
  await scroll.evaluate(node=>{node.scrollTop=0});
  await expect(history.locator('.message')).toHaveCount(60);
  await expect(scroll).toHaveAttribute('aria-busy','false');
  await scroll.evaluate(node=>{node.scrollTop=0});
  await expect(history.locator('.message')).toHaveCount(65);
  await expect(page.getByRole('button',{name:'Load older messages',exact:true})).toHaveCount(0);
  const text=await history.locator('.message p').allTextContents();
  expect(text.map(value=>Number(value.match(/message (\d+):/)![1]))).toEqual(Array.from({length:65},(_,i)=>i+1));
  await page.getByRole("button",{name:"Switch project",exact:true}).click();
  await page.getByRole('button',{name:/Internal product lab/}).click();
  await expect(history).not.toContainText('History message');
  await page.getByRole("button",{name:"Switch project",exact:true}).click();
  await page.getByRole('button',{name:/Skyra E2E Suite/}).click();
  await expect(history.locator('.message')).toHaveCount(20);
  await expect(history).toContainText('History message 65:');
  await expect(page.getByRole('button',{name:'Load older messages',exact:true})).toHaveCount(0);
});
