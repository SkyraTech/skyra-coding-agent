import {test,expect,type Page} from '@playwright/test';
async function complete(page:Page,flags='') {
  await page.goto('/?preview=1'+flags);
  await page.getByLabel('Coding task',{exact:true}).fill('Implement a safe browser deadline');
  await page.getByRole('button',{name:/^Start task/}).click();
  await page.getByRole('region',{name:'Latest task status',exact:true}).getByRole('button',{name:'Review changes',exact:true}).click();
  await page.getByRole('checkbox',{name:'I reviewed the proposed changes',exact:true}).check();
  await page.getByRole('button',{name:'Accept proposal and run protected tests',exact:true}).click();
  return page.getByRole('region',{name:'Task result details',exact:true});
}
test('chat result presents recorded proposal, files, verification and separate delivery evidence',async({page})=>{
  const result=await complete(page,'&resultSafety=1');
  await expect(result).toContainText('Checks passed');
  await expect(result).toContainText('Recorded proposal summary');
  await expect(result).not.toContainText('Recorded model configuration');
  await expect(result.getByRole('button',{name:'View changes',exact:false})).toContainText('1 file');
  expect(await result.evaluate(el=>getComputedStyle(el).borderTopWidth)).toBe('0px');
  await expect(result).toContainText('Review before applying');
  await expect(result).not.toContainText('receipts');
  await expect(result).toContainText('<img src=x');
  await expect(result.locator('img')).toHaveCount(0);
  expect(await page.evaluate(()=>Boolean((window as any).resultExecuted))).toBe(false);
  await result.getByRole('button',{name:'View changes',exact:false}).click();
  const history=page.getByRole('region',{name:'Historical task review',exact:true});
  await expect(history.getByRole('tab',{name:'Changes',exact:true})).toHaveAttribute('aria-selected','true');
  await expect(history.locator('.added')).toContainText('30_000');
  await expect(history.getByRole('button',{name:'Accept proposal and run protected tests',exact:true})).toHaveCount(0);
  await history.getByRole('tab',{name:'Overview',exact:true}).click();
  await expect(history).toContainText('Recorded protected test execution passed');
  await history.getByRole('button',{name:'View execution records',exact:true}).click();
  await expect(history.getByRole('tab',{name:'Checks',exact:true})).toHaveAttribute('aria-selected','true');
});
test('missing records stay unavailable instead of becoming a pass or an empty delivery history',async({page})=>{
  const result=await complete(page,'&resultUnavailable=1');
  await expect(result).toContainText('Test results unavailable');
  await expect(result).toContainText('Application status unavailable');
  await expect(result.locator('.outcome-confirmed')).toHaveCount(0);
  await expect(result).not.toContainText('No source-delivery receipts are recorded');
});
test('proposal from another run cannot supply the result summary or file list',async({page})=>{
  const result=await complete(page,'&resultMismatch=1');
  await expect(result).toContainText('The change summary is unavailable');
  await expect(result.locator('.outcome-files')).toHaveCount(0);
  await expect(result.getByRole('button',{name:'View changes',exact:false})).toHaveCount(0);
});
test('late result reply cannot cross a project switch',async({page})=>{
  const result=await complete(page,'&resultDelay=1');
  await expect(result).toContainText('Loading result');
  await page.getByRole('button',{name:'Switch project',exact:true}).click();
  await page.getByRole('button',{name:/Internal product lab/}).click();
  await expect.poll(()=>page.evaluate(()=>Boolean((window as any).resultReadCompleted))).toBe(true);
  await expect(page.getByRole('region',{name:'Task result details',exact:true})).toHaveCount(0);
  await expect(page.locator('.breadcrumb')).toContainText('Internal product lab');
  await expect(page.locator('.main')).not.toContainText('Apply a bounded browser operation deadline');
});
test('asynchronous result keeps the reader position when browsing earlier messages',async({page})=>{
  const result=await complete(page,'&resultDelay=1&longHistory=1');
  await expect(result).toContainText('Loading result');
  // Stay outside the automatic prepend threshold: older-page anchoring is tested separately.
  const scroll=page.locator('.conversation-scroll');await scroll.evaluate(el=>{el.scrollTop=250;el.dispatchEvent(new Event('scroll'));});
  const id=await scroll.evaluate(el=>Array.from(el.querySelectorAll<HTMLElement>('[data-message-id]')).find(row=>row.getBoundingClientRect().height>0&&row.getBoundingClientRect().bottom>el.getBoundingClientRect().top)!.dataset.messageId);
  const anchor=page.getByLabel('Session transcript').locator(`[data-message-id="${id}"]`),before=await anchor.boundingBox();
  await expect(result).toContainText('Checks passed');
  const after=await anchor.boundingBox();expect(Math.abs(after!.y-before!.y)).toBeLessThan(3);
  await page.getByRole('button',{name:'Jump to latest',exact:false}).click();
  expect(await scroll.evaluate(el=>el.scrollHeight-el.scrollTop-el.clientHeight)).toBeLessThan(48);
  await page.screenshot({path:'../../.runtime/task-outcome-chat.png'});
});
