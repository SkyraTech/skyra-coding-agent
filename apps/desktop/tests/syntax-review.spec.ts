import {test,expect,type Page} from '@playwright/test';
async function open(page:Page,flags=''){
  await page.goto('/?preview=1'+flags);
  await page.getByLabel('Coding task',{exact:true}).fill('Review a bounded code change');
  await page.getByRole('button',{name:/^Start task/}).click();
  await page.getByRole('region',{name:'Latest task status',exact:true}).getByRole('button',{name:'Review changes',exact:true}).click();
}
test('local syntax colours preserve source in all views and keyboard file navigation stays scoped',async({page})=>{
  const remote:string[]=[];page.on('request',request=>{if(!request.url().startsWith('http://127.0.0.1:1431/'))remote.push(request.url());});
  await open(page,'&multiFileReview=1');
  await expect(page.locator('.diff-code .added .hljs-number')).toHaveText('30_000');
  await expect(page.getByRole('button',{name:'Previous changed file',exact:true})).toBeDisabled();
  await page.getByRole('region',{name:'Unified file diff'}).focus();await page.keyboard.press('Alt+ArrowDown');
  await expect(page.locator('.diff-file-path')).toHaveText('src/new.ts');
  await expect(page.locator('.file-diff .hljs-keyword')).toContainText(['export','const']);
  await expect(page.getByRole('button',{name:'Next changed file',exact:true})).toBeDisabled();
  await expect(page.locator('.file-diff img')).toHaveCount(0);
  expect(await page.evaluate(()=>Boolean((window as any).reviewExecuted))).toBe(false);
  await page.getByRole('button',{name:'Previous changed file',exact:true}).click();
  await expect(page.locator('.diff-file-path')).toHaveText('src/runner.ts');
  await page.getByRole('button',{name:'Split diff',exact:true}).click();
  await expect(page.locator('.diff-code .added .hljs-number')).toHaveText('30_000');
  await page.getByRole('button',{name:'Full files',exact:true}).click();
  await expect(page.getByLabel('Proposed file content',{exact:true})).toHaveText('// Browser deadline\nexport const timeout = 30_000;\n// Keep the remaining module\n');
  await expect(page.getByRole('button',{name:'Accept proposal and run protected tests',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Expand file review',exact:true}).click();
  await page.screenshot({path:'../../.runtime/syntax-review-light.png'});
  expect(remote).toEqual([]);
});
test('change navigation reaches distinct edit regions in unified and split views',async({page})=>{
  await open(page,'&multiRegionReview=1');
  const next=page.getByRole('button',{name:'Next change',exact:true}),previous=page.getByRole('button',{name:'Previous change',exact:true});
  await expect(page.getByRole('group',{name:'Change navigation'})).toContainText('1 of 2 shown changes');
  await next.click();await expect(previous).toBeEnabled();
  await expect(page.getByRole('group',{name:'Change navigation'})).toContainText('2 of 2');
  await expect(page.locator('.diff-code [data-change-start="1"]')).toBeInViewport();
  await page.getByRole('button',{name:'Split diff',exact:true}).click();
  await previous.click();await expect(previous).toBeDisabled();
  await expect(page.locator('.diff-code [data-change-start="0"]')).toBeInViewport();
  await page.getByRole('region',{name:'Split file diff'}).focus();await page.keyboard.press('Alt+ArrowRight');
  await expect(page.locator('.diff-code [data-change-start="1"]')).toBeInViewport();
  await expect(next).toBeDisabled();
});
test('unresponsive syntax worker is terminated and plain review remains usable',async({page})=>{
  await page.addInitScript(()=>{(window as any).syntaxTerminations=0;(window as any).Worker=class{postMessage(){}terminate(){(window as any).syntaxTerminations++;}};});
  await open(page);
  await expect(page.locator('.diff-code .added')).toContainText('30_000');
  await expect.poll(()=>page.evaluate(()=>(window as any).syntaxTerminations)).toBeGreaterThan(0);
  await expect(page.locator('.hljs-keyword')).toHaveCount(0);
  await page.getByRole('button',{name:'Split diff',exact:true}).click();
  await expect(page.getByRole('region',{name:'Split file diff'})).toContainText('30_000');
});
test('worker creation failure falls back without blocking file review or approvals',async({page})=>{
  await page.addInitScript(()=>{(window as any).Worker=class{constructor(){throw new Error('Unavailable worker');}};});
  await open(page);
  await expect(page.locator('.diff-code .added')).toContainText('30_000');
  await page.getByRole('checkbox',{name:'I reviewed the proposed changes',exact:true}).check();
  await expect(page.getByRole('button',{name:'Accept proposal and run protected tests',exact:true})).toBeEnabled();
});
