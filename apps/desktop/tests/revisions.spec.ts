import {test,expect,type Page} from '@playwright/test';
async function review(page:Page,flags='revisionBudget=1'){
  await page.goto('/?preview=1&'+flags);
  await page.getByLabel('Coding task',{exact:true}).fill('Implement a bounded deadline');
  await page.getByRole('button',{name:'Start task',exact:true}).click();
  await page.getByRole('region',{name:'Latest task status',exact:true}).getByRole('button',{name:'Review changes',exact:true}).click();
}
test('review feedback requires explicit consent, preserves earlier proposal and records the correction',async({page})=>{
  await review(page);await page.getByRole('button',{name:'Request changes',exact:true}).click();
  const send=page.getByRole('button',{name:'Send feedback and request correction',exact:true});await expect(send).toBeDisabled();
  await page.getByLabel('Review feedback',{exact:true}).fill('Keep the deadline bounded and fix its compiler error.');await expect(send).toBeDisabled();
  await page.getByRole('checkbox',{name:/I approve sending this feedback/}).check();await send.click();
  await expect(page.locator('.review-description')).toContainText('Address the requested deadline review.');
  await page.getByText('Earlier proposals (1)',{exact:true}).click();await page.getByRole('button',{name:/View proposal 1/}).click();
  const previous=page.getByRole('region',{name:'Earlier proposal review',exact:true});await expect(previous).toContainText('Earlier proposal · read only');
  await expect(previous.getByRole('button',{name:'Accept proposal and run protected tests',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Return to current proposal',exact:false}).click();
  await expect(page.locator('.review-description')).toContainText('Address the requested deadline review.');
  await expect(page.locator('.transcript')).toContainText('Keep the deadline bounded and fix its compiler error.');
  await expect(page.locator('.transcript')).toContainText('Changes requested');
});
test('one-call task explains the exhausted allowance rather than inventing extra permission',async({page})=>{
  await review(page,'');await expect(page.getByRole('region',{name:'Proposal corrections'})).toContainText('No correction allowance remains');
  await expect(page.getByRole('button',{name:'Request changes',exact:true})).toHaveCount(0);
});
test('lost response recovers the saved exact request after panel remount without duplicate feedback',async({page})=>{
  await review(page,'revisionBudget=1&lostRevision=1');await page.getByRole('button',{name:'Request changes',exact:true}).click();
  await page.getByLabel('Review feedback',{exact:true}).fill('Repair exactly the reported compiler issue.');await page.getByRole('checkbox',{name:/I approve sending this feedback/}).check();await page.getByRole('button',{name:'Send feedback and request correction',exact:true}).click();
  await page.getByRole('tab',{name:'Overview',exact:true}).click();
  await page.getByRole('button',{name:'Recover saved correction',exact:true}).click();
  await expect(page.getByRole('button',{name:'Recover saved correction',exact:true})).toHaveCount(0);
  await expect(page.locator('.transcript .message.user').filter({hasText:'Repair exactly the reported compiler issue.'})).toHaveCount(1);
});
test('feedback draft survives closing and reopening the review panel',async({page})=>{
  await review(page);await page.getByRole('button',{name:'Request changes',exact:true}).click();await page.getByLabel('Review feedback',{exact:true}).fill('Retain this unsent review.');
  await page.getByRole('tab',{name:'Overview',exact:true}).click();await page.getByRole('tab',{name:'Changes',exact:true}).click();await page.getByRole('button',{name:'Request changes',exact:true}).click();
  await expect(page.getByLabel('Review feedback',{exact:true})).toHaveValue('Retain this unsent review.');
});

test('corrupt correction journal is preserved and blocks competing proposal acceptance',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('skyra.code.revision-intent.v1.project.session.task','{"invalid":true}'));
  await review(page);await expect(page.getByRole('region',{name:'Proposal corrections'}).getByRole('alert')).toContainText('Saved correction data is invalid');
  await expect(page.getByRole('checkbox',{name:'I reviewed the proposed changes',exact:true})).toBeDisabled();
  await expect(page.getByRole('button',{name:'Accept proposal and run protected tests',exact:true})).toBeDisabled();
  expect(await page.evaluate(()=>localStorage.getItem('skyra.code.revision-intent.v1.project.session.task'))).toBe('{"invalid":true}');
});

test('owner setup explicitly reserves the per-task correction allowance',async({page})=>{
  await page.goto('/?preview=1');await page.getByRole('button',{name:/Settings/}).click();await page.getByRole('tab',{name:'Project access',exact:true}).click();
  await page.getByRole('button',{name:'Configure coding access',exact:true}).click();
  await page.getByLabel('Total model-call budget',{exact:true}).fill('4');await page.getByLabel('Model calls reserved per task',{exact:true}).fill('2');
  await page.getByRole('button',{name:'Review connection',exact:true}).click();await page.getByText('Inspect files, hashes, provider and protected command').click();
  await expect(page.locator('.setup-plan')).toContainText('"max_calls": 2');await expect(page.locator('.setup-plan')).toContainText('"max_cycles": 2');
  await page.getByLabel('Model calls reserved per task',{exact:true}).fill('5');await expect(page.getByRole('button',{name:'Review connection',exact:true})).toBeDisabled();
});
