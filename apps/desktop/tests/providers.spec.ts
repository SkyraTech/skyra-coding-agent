import {test,expect} from '@playwright/test';

async function settings(page:import('@playwright/test').Page){
  await page.getByRole('button',{name:/Settings/}).click();
  await page.getByRole('tab',{name:'Providers & keys',exact:true}).click();
  const panel=page.getByRole('region',{name:'Model provider catalogue'});
  await expect(panel.locator('.provider-editor')).toBeAttached();
  if(!await panel.locator('.provider-editor').evaluate(node=>(node as HTMLDetailsElement).open))await panel.getByText('Add a provider',{exact:true}).click();
  return panel;
}

test('provider catalogue supports metadata creation and disabling without exposing secrets',async({page})=>{
  await page.goto('/?preview=1');const panel=await settings(page);
  await expect(panel.getByText('No providers configured yet.')).toBeVisible();
  await panel.getByLabel('Provider code',{exact:true}).fill('groq');
  await panel.getByLabel('Display name',{exact:true}).fill('Groq');
  await panel.getByLabel('Protocol',{exact:true}).selectOption('openai_chat_completions');
  await panel.getByLabel('API base URL',{exact:true}).fill('https://api.groq.com/openai/v1');
  await panel.getByLabel('Available in catalogue',{exact:true}).check();
  await panel.getByRole('button',{name:'Add provider',exact:true}).click();
  await expect(panel.locator('.provider-identity')).toContainText('Groq');
  await expect(panel.locator('.provider-availability')).toContainText('Available');
  await panel.getByRole('button',{name:'Edit Groq',exact:true}).click();
  await panel.getByLabel('Available in catalogue',{exact:true}).uncheck();
  await panel.getByRole('button',{name:'Save provider',exact:true}).click();
  await expect(panel.getByRole('list')).toContainText('Disabled');
  await expect(panel).toContainText('Existing coding connections are unchanged');
  await expect(panel.getByLabel(/API key|password/i)).toHaveCount(0);
});

test('uncertain provider write survives Settings remount and reconciles one original request',async({page})=>{
  await page.goto('/?preview=1&provider_lost=1');let panel=await settings(page);
  await panel.getByLabel('Provider code',{exact:true}).fill('gemini');
  await panel.getByLabel('Display name',{exact:true}).fill('Gemini');
  await panel.getByLabel('API base URL',{exact:true}).fill('https://generativelanguage.googleapis.com/v1beta');
  await panel.getByRole('button',{name:'Add provider',exact:true}).click();
  await expect(panel.getByRole('button',{name:'Reconcile saved provider request'})).toBeVisible();
  await expect(panel.getByLabel('Provider code',{exact:true})).toBeDisabled();
  const original=await page.evaluate(()=>Object.values(localStorage).find(v=>v.includes('"request_id"')));
  const twin=await page.context().newPage();await twin.goto('/?preview=1');
  const twinPanel=await settings(twin);
  await expect(twinPanel.getByLabel('Provider code',{exact:true})).toBeDisabled();
  expect(await twin.evaluate(()=>Object.values(localStorage).find(v=>v.includes('"request_id"')))).toBe(original);
  await twin.close();
  await page.getByRole('button',{name:'Close settings',exact:true}).click();panel=await settings(page);
  expect(await page.evaluate(()=>Object.values(localStorage).find(v=>v.includes('"request_id"')))).toBe(original);
  await panel.getByRole('button',{name:'Reconcile saved provider request'}).click();
  await expect(panel.getByRole('button',{name:'Edit Gemini',exact:true})).toHaveCount(1);
  await expect(panel.getByRole('button',{name:'Reconcile saved provider request'})).toHaveCount(0);
});

test('provider form rejects endpoints carrying credentials before persistence',async({page})=>{
  await page.goto('/?preview=1');const panel=await settings(page);
  await panel.getByLabel('Provider code',{exact:true}).fill('unsafe');
  await panel.getByLabel('Display name',{exact:true}).fill('Unsafe endpoint');
  await panel.getByLabel('API base URL',{exact:true}).fill('https://user:password@example.com');
  await panel.getByRole('button',{name:'Add provider',exact:true}).click();
  await expect(panel.getByRole('alert')).toContainText('without credentials');
  expect(await page.evaluate(()=>Object.values(localStorage).join(' '))).not.toContain('user:password');
  await expect(panel.getByRole('button',{name:'Edit Unsafe endpoint',exact:true})).toHaveCount(0);
});
