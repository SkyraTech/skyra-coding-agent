import {test,expect} from '@playwright/test';
async function ready(page:import('@playwright/test').Page){
  await expect(page.locator('.conversation-scroll')).toHaveAttribute('aria-busy','false');
  await page.evaluate(()=>document.fonts.ready);
}

test('compact history rail has close markers and scrolling works without native scrollbar chrome',async({page})=>{
  await page.goto('/?preview=1&longHistory=1');
  await ready(page);
  const scroll=page.locator('.conversation-scroll');
  await expect(page.locator('.message')).toHaveCount(20);
  expect(await scroll.evaluate(el=>getComputedStyle(el).scrollbarWidth)).toBe('none');
  const markers=page.locator('.conversation-marker');
  await page.evaluate(()=>document.fonts.ready);
  const [first,second]=await markers.evaluateAll(nodes=>nodes.slice(0,2).map(node=>{const box=node.getBoundingClientRect();return {height:box.height,y:box.y};}));
  expect(first.height).toBeLessThanOrEqual(16);
  expect(second.y-first.y).toBeLessThanOrEqual(16);
  const before=await scroll.evaluate(el=>el.scrollTop);
  await scroll.hover();await page.mouse.wheel(0,-200);
  await expect.poll(()=>scroll.evaluate(el=>el.scrollTop)).toBeLessThan(before);
  await page.screenshot({path:'../../.runtime/compact-history-rail.png'});
});

test('turn rail previews local text with hover, keyboard dismissal and message navigation',async({page})=>{
  await page.goto('/?preview=1&longHistory=1');
  await ready(page);
  const rail=page.getByRole('navigation',{name:'Loaded conversation turns'});
  const marker=rail.getByRole('button').first();
  await marker.hover();
  const preview=rail.getByRole('tooltip');
  await expect(preview).toContainText('History message 47');
  await preview.hover();
  await expect(preview).toBeVisible();
  await marker.focus();await page.keyboard.press('Escape');
  await expect(preview).toHaveCount(0);
  await marker.blur();await marker.focus();
  await expect(preview).toBeVisible();
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-message-id="47"]')).toBeFocused();
  await expect(page.locator('[data-message-id="47"]')).toBeInViewport();
  await expect(preview).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Load older messages',exact:true})).toHaveCount(0);
});

test('messages have flat surfaces and previews cannot interpret hostile content',async({page})=>{
  await page.goto('/?preview=1&searchSafety=1');
  await ready(page);
  const user=page.locator('.message.user').last();
  expect(await user.evaluate(el=>getComputedStyle(el).borderTopWidth)).toBe('0px');
  expect(await user.evaluate(el=>getComputedStyle(el).backgroundColor)).toBe('rgba(0, 0, 0, 0)');
  const rail=page.getByRole('navigation',{name:'Loaded conversation turns'});
  await rail.getByRole('button').last().focus();
  await expect(rail.getByRole('tooltip')).toContainText('<img');
  await expect(rail.locator('img')).toHaveCount(0);
  expect(await page.evaluate(()=>Boolean((window as any).searchExecuted))).toBe(false);
});

test('scroll burst loads one bounded page and retains unique chronological records',async({page})=>{
  await page.goto('/?preview=1&longHistory=1');
  const scroll=page.locator('.conversation-scroll');
  await expect(page.locator('.message')).toHaveCount(20);
  await scroll.evaluate(el=>{el.scrollTop=0;for(let i=0;i<15;i++)el.dispatchEvent(new Event('scroll'));});
  await expect(page.locator('.message')).toHaveCount(40);
  const ids=await page.locator('.message').evaluateAll(nodes=>nodes.map(n=>Number(n.getAttribute('data-message-id'))));
  expect(new Set(ids).size).toBe(40);
  expect(ids).toEqual([...ids].sort((a,b)=>a-b));
  await page.screenshot({path:'../../.runtime/conversation-navigation-light.png'});
  await page.getByRole('button',{name:/Settings/}).click();
  await page.getByLabel('Appearance',{exact:true}).selectOption('dark');
  await page.keyboard.press('Escape');
  await page.screenshot({path:'../../.runtime/conversation-navigation-dark.png'});
});

test('new saved activity preserves the reader position and offers a return to the latest update',async({page})=>{
  await page.goto('/?preview=1&longHistory=1');
  await page.getByLabel('Coding task',{exact:true}).fill('Review a bounded runner change');
  await page.getByRole('button',{name:/^Start task/}).click();
  const scroll=page.locator('.conversation-scroll');
  await scroll.evaluate(el=>{el.scrollTop=250;});
  const before=await scroll.evaluate(el=>el.scrollTop);
  await page.getByRole('button',{name:'Inspector',exact:false}).click();
  await page.getByRole('button',{name:'Record status in history',exact:true}).click();
  await expect(page.getByRole('button',{name:'New response',exact:false})).toBeVisible();
  expect(Math.abs(await scroll.evaluate(el=>el.scrollTop)-before)).toBeLessThan(3);
  await page.getByRole('button',{name:'New response',exact:false}).click();
  expect(await scroll.evaluate(el=>el.scrollHeight-el.scrollTop-el.clientHeight)).toBeLessThan(48);
});

test('touch users can preview a request before choosing to jump',async({browser})=>{
  const context=await browser.newContext({hasTouch:true});
  const page=await context.newPage();
  try {
    await page.goto('/?preview=1&longHistory=1');
    const rail=page.getByRole('navigation',{name:'Loaded conversation turns'});
    const marker=rail.getByRole('button').first();
    await marker.tap();
    await expect(rail.getByRole('tooltip')).toContainText('History message 47');
    await marker.tap();
    await expect(page.locator('[data-message-id="47"]')).toBeFocused();
    await expect(rail.getByRole('tooltip')).toHaveCount(0);
  } finally {await context.close();}
});
