import {test,expect} from '@playwright/test';
async function setup(page:import('@playwright/test').Page){
  await page.getByRole('button',{name:/Settings/}).click();await page.getByRole('tab',{name:'Models',exact:true}).click();return page.getByRole('region',{name:'Project model setup'});
}
async function choose(panel:import('@playwright/test').Locator){
  await panel.getByLabel('Coding model',{exact:true}).selectOption('11111111-1111-4111-8111-111111111111');
  await panel.getByLabel('Protected key slot',{exact:true}).selectOption('GROQ_API_KEY_1');
  await panel.getByRole('button',{name:'Register model binding',exact:true}).click();
}
test('registering a model starts no work and hands the exact provider to existing access review',async({page})=>{
  await page.goto('/?preview=1');const panel=await setup(page);await choose(panel);
  await panel.getByRole('button',{name:'Review access for openai/gpt-oss-20b',exact:true}).click();
  await expect(page.getByLabel('Online provider',{exact:true})).toHaveValue(/^catalogue_/);
  await expect(page.getByRole('button',{name:'Review connection',exact:true})).toBeEnabled();
  await expect(page.getByRole('button',{name:'Approve scoped connection',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Close coding setup',exact:true}).click();
  await expect(page.getByRole("button",{name:"Select model",exact:false})).toHaveAttribute("data-value",'connection');
});
test('lost binding response retains its original request through Settings remount',async({page})=>{
  await page.goto('/?preview=1&binding_lost=1');let panel=await setup(page);await choose(panel);
  await expect(panel.getByRole('button',{name:'Reconcile model binding'})).toBeVisible();
  const original=await page.evaluate(()=>localStorage.getItem('skyra.code.model-binding-intent.v1.project'));
  await page.getByRole('button',{name:'Close settings',exact:true}).click();panel=await setup(page);
  expect(await page.evaluate(()=>localStorage.getItem('skyra.code.model-binding-intent.v1.project'))).toBe(original);
  await panel.getByRole('button',{name:'Reconcile model binding'}).click();
  await expect(panel.getByRole('button',{name:'Review access for openai/gpt-oss-20b',exact:true})).toHaveCount(1);
});
test('each chat remembers its model preference without granting access to an unapproved model',async({page})=>{
  await page.goto('/?preview=1&extraChat=1');const select=page.getByRole('button',{name:'Select model',exact:false});
  await select.click();
  await page.locator('[role=option][data-value="catalogue:11111111-1111-4111-8111-111111111111"]').click();
  await page.reload();await expect(select).toHaveAttribute('data-value','catalogue:11111111-1111-4111-8111-111111111111');
  await page.getByRole('navigation',{name:'Sessions'}).locator('.session-item').filter({hasText:'New chat'}).click();
  await expect(select).toHaveAttribute('data-value','connection');
  await page.getByRole('navigation',{name:'Sessions'}).locator('.session-item').filter({hasText:'Build the reusable'}).click();
  await expect(select).toHaveAttribute('data-value','catalogue:11111111-1111-4111-8111-111111111111');
  await select.click();await page.locator('[role=option][data-value="connection"]').click();await page.reload();await expect(select).toHaveAttribute('data-value','connection');
});
