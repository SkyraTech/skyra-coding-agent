import {test,expect} from '@playwright/test';

test('stale probe evidence is not a default but remains explicitly selectable',async({page})=>{
  await page.goto('/?preview=1&noAccess=1&staleModelProbe=1');
  const picker=page.getByRole('button',{name:'Select model',exact:false});
  await expect(picker).toHaveAttribute('data-value','');
  await picker.click();
  await page.locator('[role=option][data-model="openai/gpt-oss-20b"]').click();
  await expect(picker).toContainText('GPT-OSS 20B');
  expect(await page.evaluate(()=>localStorage.getItem('skyra.code.model-binding-intent.v1.project'))).toBeNull();
});

test('default model has no setup headings and sits beside a circular arrow submit control',async({page})=>{
  await page.goto('/?preview=1&noAccess=1&pickerModels=1');
  const picker=page.getByRole('button',{name:'Select model',exact:false}),submit=page.getByRole('button',{name:'Start task',exact:true});
  await expect(picker).toContainText('GPT-OSS 120B');
  await expect(page.locator('.composer')).not.toContainText(/setup required|Choose model & access|Model & approved access|MESSAGE SKYRA CODE/);
  expect(await submit.textContent()).toBe('↑');
  const left=await picker.boundingBox(),right=await submit.boundingBox();
  expect(left!.x+left!.width).toBeLessThanOrEqual(right!.x);
  expect(Math.abs(right!.width-right!.height)).toBeLessThan(1);
  expect(await submit.evaluate(el=>getComputedStyle(el).borderRadius)).toBe('50%');
  await picker.click();
  await expect(page.getByRole('listbox',{name:'Available models'}).getByRole('option')).toHaveCount(4);
  await expect(page.getByRole('listbox')).not.toContainText('setup');
  await page.screenshot({path:'../../.runtime/compact-model-picker-light.png'});
  await page.keyboard.press('ArrowDown');await page.keyboard.press('Enter');
  await expect(picker).toContainText('GPT-OSS 20B');await expect(picker).toBeFocused();
  expect(await page.evaluate(()=>localStorage.getItem('skyra.code.model-binding-intent.v1.project'))).toBeNull();
  await page.reload();await expect(picker).toContainText('GPT-OSS 20B');
  await page.getByRole('button',{name:/Settings/}).click();
  await page.getByLabel('Appearance',{exact:true}).selectOption('dark');await page.keyboard.press('Escape');
  await picker.click();await page.screenshot({path:'../../.runtime/compact-model-picker-dark.png'});
  await page.keyboard.press('Escape');await expect(picker).toBeFocused();await expect(page.getByRole('listbox')).toHaveCount(0);
});

test('an unavailable explicit preference never silently switches to another model',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('skyra.code.model-preference.v1.project.session','missing-model'));
  await page.goto('/?preview=1&noAccess=1&pickerModels=1');
  await expect(page.getByRole('button',{name:'Select model',exact:false})).toHaveAttribute('data-value','');
  await page.getByLabel('Coding task',{exact:true}).fill('Keep this draft');
  await expect(page.getByRole('button',{name:'Start task',exact:true})).toBeDisabled();
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Keep this draft');
});
