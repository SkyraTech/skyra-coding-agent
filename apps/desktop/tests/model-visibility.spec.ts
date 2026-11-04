import {test,expect,type Page} from '@playwright/test';
const picker=(page:Page)=>page.getByRole('button',{name:'Select model',exact:false});
const settings=async(page:Page)=>{await page.getByRole('button',{name:/Settings/}).click();await page.getByRole('tab',{name:'Models',exact:true}).click();};
test('all catalogue models can be hidden and restored without granting access',async({page})=>{
  await page.goto('/?preview=1&noAccess=1&pickerModels=1');
  await expect(picker(page)).toContainText('GPT-OSS 120B');
  await settings(page);
  const failed=page.getByRole('checkbox',{name:'Show Google Gemini gemini-3.8-flash in chat dropdown',exact:true});
  await expect(failed).toBeChecked();await failed.uncheck();
  await page.keyboard.press('Escape');await picker(page).click();
  await expect(page.locator('[role=option][data-model="gemini-3.8-flash"]')).toHaveCount(0);
  await expect(page.locator('[role=option][data-model="openai/gpt-oss-20b"]')).toBeVisible();
  await page.keyboard.press('Escape');await page.reload();await settings(page);
  await expect(failed).not.toBeChecked();
  await failed.check();await page.getByRole('searchbox',{name:'Search available models'}).fill('gemini');
  await expect(page.locator('.model-visibility-list')).not.toContainText('GPT-OSS');
  await page.screenshot({path:'../../.runtime/model-visibility-light.png'});
  await page.getByRole('button',{name:'Close settings',exact:true}).click();await picker(page).click();
  await expect(page.locator('[role=option][data-model="gemini-3.8-flash"]')).toBeVisible();
  expect(await page.evaluate(()=>localStorage.getItem('skyra.code.model-binding-intent.v1.project'))).toBeNull();
});
test('hiding the selected model preserves the draft and never silently chooses another provider',async({page})=>{
  await page.goto('/?preview=1&noAccess=1&pickerModels=1');
  await expect(picker(page)).toContainText('GPT-OSS 120B');
  await page.getByLabel('Coding task',{exact:true}).fill('Keep my unsent request');
  await settings(page);
  await page.getByRole('checkbox',{name:'Show Groq openai/gpt-oss-120b in chat dropdown',exact:true}).uncheck();
  await page.keyboard.press('Escape');
  await expect(picker(page)).toHaveAttribute('data-model','');
  await expect(page.getByRole('button',{name:'Start task',exact:true})).toBeDisabled();
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Keep my unsent request');
  await picker(page).click();await page.locator('[role=option][data-model="openai/gpt-oss-20b"]').click();
  await expect(picker(page)).toHaveAttribute('data-model','openai/gpt-oss-20b');
});
test('hide all leaves an explicit empty picker and settings can recover it',async({page})=>{
  await page.goto('/?preview=1&noAccess=1&pickerModels=1');
  await expect(picker(page)).toContainText('GPT-OSS 120B');await settings(page);
  await page.getByRole('button',{name:'Hide all models',exact:true}).click();await page.keyboard.press('Escape');
  await picker(page).click();await expect(page.getByRole('listbox')).toContainText('No visible models');
  await expect(page.getByRole('listbox',{name:'Available models'}).getByRole('option')).toHaveCount(0);
  await page.keyboard.press('Escape');await settings(page);await page.getByRole('button',{name:'Show all models',exact:true}).click();
  await page.keyboard.press('Escape');await picker(page).click();await expect(page.getByRole('listbox',{name:'Available models'}).getByRole('option')).toHaveCount(4);
});
test('corrupt visibility is preserved and blocks selection until explicit recovery',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('skyra.code.model-visibility.v1','corrupt'));
  await page.goto('/?preview=1&noAccess=1&pickerModels=1');await settings(page);
  await expect(page.locator('.model-visibility [role=alert]')).toContainText('could not be read');
  expect(await page.evaluate(()=>localStorage.getItem('skyra.code.model-visibility.v1'))).toBe('corrupt');
  await page.getByRole('button',{name:'Restore model visibility defaults',exact:true}).click();
  await expect(page.locator('.model-visibility [role=alert]')).toHaveCount(0);
  await page.keyboard.press('Escape');await picker(page).click();await expect(page.getByRole('listbox',{name:'Available models'}).getByRole('option')).toHaveCount(4);
});
test('visibility changes in another window are applied to the open chat',async({context,page})=>{
  await page.goto('/?preview=1&noAccess=1&pickerModels=1');await expect(picker(page)).toContainText('GPT-OSS 120B');
  const other=await context.newPage();await other.goto('/?preview=1&noAccess=1&pickerModels=1');await settings(other);
  await other.getByRole('checkbox',{name:'Show Groq openai/gpt-oss-120b in chat dropdown',exact:true}).uncheck();
  await expect(picker(page)).toHaveAttribute('data-model','');
  await other.close();
});

test('visibility is provider-specific when two providers list the same model code',async({page})=>{
  await page.goto('/?preview=1&noAccess=1&pickerModels=1&duplicateModels=1');
  await expect(picker(page)).toContainText('GPT-OSS 120B');await settings(page);
  await page.getByRole('checkbox',{name:'Show Groq openai/gpt-oss-20b in chat dropdown',exact:true}).uncheck();
  await expect(page.getByRole('checkbox',{name:'Show NVIDIA NIM openai/gpt-oss-20b in chat dropdown',exact:true})).toBeChecked();
  await page.keyboard.press('Escape');await picker(page).click();
  const models=page.locator('[role=option][data-model="openai/gpt-oss-20b"]');
  await expect(models).toHaveCount(1);await expect(models).toContainText('NVIDIA NIM');
});
