import {test,expect} from '@playwright/test';

test('earlier result stays beside its turn through follow-up and reload',async({page})=>{
  await page.goto('/?preview=1');
  const saved=page.getByRole('region',{name:'Saved task result',exact:true});
  await expect(saved).toContainText('Correct the previous answer.');
  await expect(saved).toContainText('Changes applied');
  await page.getByLabel('Coding task',{exact:true}).fill('Build the next feature');
  await page.getByRole('button',{name:'Start task',exact:true}).click();
  await page.locator('.conversation-scroll').evaluate(el=>el.scrollTop=0);
  await expect(saved).toHaveCount(1);
  await expect(saved).toContainText('Correct the previous answer.');
  await expect(page.getByRole('region',{name:'Latest task status',exact:true})).toContainText('Proposal ready for review');
  await page.reload();await expect(saved).toContainText('Correct the previous answer.');
});

test('saved result links open exact read-only files without replacing current work',async({page})=>{
  await page.goto('/?preview=1');
  const saved=page.getByRole('region',{name:'Saved task result',exact:true});
  await expect(saved).toContainText('Correct the previous answer.');
  await saved.getByRole('button',{name:'View changes',exact:false}).click();
  const history=page.getByRole('region',{name:'Historical task review',exact:true});
  await expect(history.locator('.added')).toContainText('42');
  await expect(history.getByRole('button',{name:'Accept proposal and run protected tests',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Close details panel',exact:true}).click();
  await expect(saved).toContainText('Correct the previous answer.');
});

test('foreign saved references expose no summary, changes or pass status',async({page})=>{
  await page.goto('/?preview=1&foreignHistory=1');
  const saved=page.getByRole('region',{name:'Saved task result',exact:true});
  await expect(saved.getByRole('alert')).toContainText('could not be verified');
  await expect(saved).not.toContainText('Correct the previous answer');
  await expect(saved).not.toContainText('Checks passed');
  await expect(saved.getByRole('button',{name:'View changes',exact:false})).toHaveCount(0);
});

test('repeated status records produce one saved result, not duplicate assistant summaries',async({page})=>{
  await page.goto('/?preview=1&savedResultDuplicate=1');
  const saved=page.getByRole('region',{name:'Saved task result',exact:true});
  await expect(saved).toHaveCount(1);await expect(saved).toContainText('Correct the previous answer.');
  await page.reload();await expect(saved).toHaveCount(1);await expect(saved).toContainText('Correct the previous answer.');
});

test('offscreen evidence is lazy and delayed results preserve the reading anchor',async({page})=>{
  await page.goto('/?preview=1&savedResultLazy=1&savedResultDelay=1');
  await expect(page.locator('.message')).toHaveCount(19);
  expect(await page.evaluate(()=>(window as unknown as {savedEvidenceReads?:number}).savedEvidenceReads||0)).toBe(0);
  const scroll=page.locator('.conversation-scroll');await scroll.evaluate(el=>{el.scrollTop=140;el.dispatchEvent(new Event('scroll'));});
  const saved=page.getByRole('region',{name:'Saved task result',exact:true});await expect(saved).toContainText('Loading result');
  const id=await scroll.evaluate(el=>Array.from(el.querySelectorAll<HTMLElement>('[data-message-id]')).find(row=>row.getBoundingClientRect().height>0&&row.getBoundingClientRect().bottom>el.getBoundingClientRect().top)!.dataset.messageId);
  const anchor=page.locator(`[data-message-id="${id}"]`),before=await anchor.boundingBox();
  await expect(saved).toContainText('Correct the previous answer.');
  const after=await anchor.boundingBox();expect(Math.abs(after!.y-before!.y)).toBeLessThan(3);
});
