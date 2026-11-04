import {test,expect} from '@playwright/test';
async function review(page:any,flags='') {
  await page.goto('/?preview=1'+flags);
  await page.getByLabel('Coding task',{exact:true}).fill('Implement the selected feature');
  await page.getByRole('button',{name:/^Start task/}).click();
  await page.getByRole('button',{name:'Inspector',exact:false}).click();
  await page.getByRole('tab',{name:'Changes',exact:true}).click();
}
test('file review switches unified/split/full views and expanded review restores focus',async({page})=>{
  await review(page,'&multiFileReview=1');
  const files=page.getByRole('navigation',{name:'Changed files',exact:true});
  await expect(files.getByRole('button')).toHaveCount(2);
  await expect(page.getByRole('region',{name:'Unified file diff'})).toContainText('timeout = 30_000');
  await page.getByRole('button',{name:'Split diff',exact:true}).click();
  await expect(page.getByRole('region',{name:'Split file diff'})).toContainText('timeout = 0');
  await page.getByRole('button',{name:'Full files',exact:true}).click();
  await expect(page.locator('.full-file-pair .removed')).toContainText('// Keep the remaining module');
  await expect(page.locator('.full-file-pair .added')).toContainText('export const timeout = 30_000;');
  await page.getByRole('button',{name:'Expand file review',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'File change review',exact:true});
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button',{name:'Full files',exact:true})).toHaveAttribute('aria-pressed','true');
  await dialog.getByRole('button',{name:'Added src/new.ts',exact:true}).click();
  await expect(dialog.locator('.diff-toolbar')).toContainText('Added');
  await dialog.getByRole('button',{name:'Unified diff',exact:true}).click();
  await expect(dialog.getByRole('region',{name:'Unified file diff'})).toContainText('<img src=x');
  await expect(dialog.locator('img')).toHaveCount(0);
  expect(await page.evaluate(()=>Boolean((window as any).reviewExecuted))).toBe(false);
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Expand file review',exact:true})).toBeFocused();
  await expect(files.getByRole('button',{name:'Added src/new.ts',exact:true})).toHaveAttribute('aria-current','true');
  await expect(page.getByRole('button',{name:'Unified diff',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.getByRole('button',{name:'Accept proposal and run protected tests',exact:true})).toBeDisabled();
});

test('file filtering preserves proposal scope and split lines share one scroll surface',async({page})=>{
  await review(page,'&multiFileReview=1');
  const filter=page.getByRole('searchbox',{name:'Filter changed files'});
  await filter.fill('new.ts');
  const files=page.getByRole('navigation',{name:'Changed files',exact:true});
  await expect(files.getByRole('button')).toHaveCount(1);
  await files.getByRole('button').click();
  await expect(page.locator('.review-scope-note')).toContainText('all 2 files');
  await page.getByRole('button',{name:'Split diff',exact:true}).click();
  expect(await page.locator('.split-row>div').evaluateAll(nodes=>nodes.every(node=>getComputedStyle(node).overflowX==='visible'))).toBe(true);
  await filter.fill('nothing-matches');
  await expect(files.getByRole('button')).toHaveCount(0);
  await expect(page.locator('.file-empty')).toContainText('No');
  await filter.fill('');
  await expect(files.getByRole('button')).toHaveCount(2);
  await files.getByRole('button',{name:'Modified src/runner.ts',exact:true}).click();
  await expect(page.getByRole('button',{name:'Split diff',exact:true})).toHaveAttribute('aria-pressed','true');
});
test('foreign proposal binding cannot expose changes or approval controls',async({page})=>{
  await review(page,'&invalidReview=1');
  await expect(page.locator('.review-pane [role=alert]')).toContainText('Invalid proposal review binding');
  await expect(page.getByRole('group',{name:'Change view',exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Accept proposal and run protected tests',exact:true})).toHaveCount(0);
});
test('large files fall back to complete text without rendering unbounded diff rows',async({page})=>{
  await review(page,'&largeReview=1');
  await expect(page.getByRole('button',{name:'Full files',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.getByRole('button',{name:'Unified diff',exact:true})).toBeDisabled();
  await expect(page.locator('.file-diff')).toContainText('Line diff exceeds the display budget');
  expect(await page.getByLabel('Proposed file content',{exact:true}).textContent()).toBe('// retained\n'.repeat(6001)+'export const timeout = 30_000;\n');
  await expect(page.locator('.diff-row')).toHaveCount(0);
});
test('expanded file review remains within a compact window',async({page})=>{
  await page.setViewportSize({width:760,height:700});
  await review(page,'&multiFileReview=1');
  await page.getByRole('button',{name:'Expand file review',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'File change review',exact:true});
  await expect(dialog.getByRole('button',{name:'Close file review',exact:true})).toBeInViewport();
  const box=await dialog.boundingBox();expect(box!.width).toBeLessThan(760);
  await dialog.getByRole('button',{name:'Split diff',exact:true}).click();
  expect(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true);
  await page.screenshot({path:'../../.runtime/file-review-compact.png'});
});

test('split review keeps equal columns and complete long lines readable',async({page})=>{
  await review(page,'&longLineReview=1');
  await page.getByRole('button',{name:'Split diff',exact:true}).click();
  await page.getByRole('checkbox',{name:'Show unchanged lines',exact:true}).check();
  const split=page.getByRole('region',{name:'Split file diff'});
  const columns=await split.locator('.split-head span').evaluateAll(nodes=>nodes.map(node=>node.getBoundingClientRect().width));
  expect(Math.abs(columns[0]-columns[1])).toBeLessThan(2);
  expect(await split.evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true);
  await expect(split).toContainText('long source identifier '.repeat(90).trim());
  const lines=split.locator('.line-number');
  expect(await lines.evaluateAll(nodes=>nodes.every(node=>getComputedStyle(node).whiteSpace==='nowrap'))).toBe(true);
  await page.getByRole('button',{name:'Expand file review',exact:true}).click();
  await page.screenshot({path:'../../.runtime/split-long-line-review.png'});
});

