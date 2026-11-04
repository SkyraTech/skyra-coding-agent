import {test,expect} from '@playwright/test';

test('settings has focused categories and fixed controls instead of one long form',async({page})=>{
  await page.goto('/?preview=1&pickerModels=1');await page.getByRole('button',{name:/Settings/}).click();
  const dialog=page.getByRole('dialog',{name:'Settings',exact:true});
  await expect(dialog.getByRole('tab')).toHaveCount(5);
  await expect(dialog.getByRole('tabpanel')).toHaveCount(1);
  await expect(dialog.getByLabel('Appearance',{exact:true})).toBeVisible();
  await expect(dialog.getByRole('region',{name:'Model provider catalogue'})).toHaveCount(0);
  await dialog.getByRole('tab',{name:'Models',exact:true}).click();
  await expect(dialog.getByRole('heading',{name:'Models in chat dropdown'})).toBeVisible();
  await dialog.locator('.preferences-content').evaluate(node=>{node.scrollTop=node.scrollHeight;});
  await expect(dialog.getByRole('button',{name:'Close settings',exact:true})).toBeInViewport();
  await expect(dialog.getByRole('tab',{name:'Appearance',exact:true})).toBeInViewport();
  expect(await dialog.evaluate(node=>node.scrollHeight<=node.clientHeight+1)).toBe(true);
  await dialog.getByRole('tab',{name:'Models',exact:true}).click();
  await page.screenshot({path:'../../.runtime/settings-models-light.png'});
});

test('category changes preserve provider drafts without issuing a save',async({page})=>{
  await page.goto('/?preview=1');await page.getByRole('button',{name:/Settings/}).click();
  await page.getByRole('tab',{name:'Providers & keys',exact:true}).click();
  const editor=page.locator('.provider-editor');await expect(editor).toBeAttached();await expect(editor).not.toHaveAttribute('open','');
  await editor.getByText('Add a provider',{exact:true}).click();
  await page.getByLabel('Display name',{exact:true}).fill('Unsent provider draft');
  await page.getByRole('tab',{name:'Models',exact:true}).click();
  await page.getByRole('tab',{name:'Providers & keys',exact:true}).click();
  await expect(page.getByLabel('Display name',{exact:true})).toHaveValue('Unsent provider draft');
  expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('skyra.code.provider-intent.')))).toEqual([]);
});

test('keyboard navigation and Escape restore settings launcher focus',async({page})=>{
  await page.goto('/?preview=1');const launcher=page.getByRole('button',{name:/Settings/});await launcher.click();
  await page.getByRole('tab',{name:'Appearance',exact:true}).focus();await page.keyboard.press('End');
  await expect(page.getByRole('tab',{name:'About',exact:true})).toBeFocused();
  await expect(page.getByRole('tabpanel',{name:'About',exact:true})).toBeVisible();
  await page.keyboard.press('Home');await expect(page.getByRole('tab',{name:'Appearance',exact:true})).toBeFocused();
  await page.keyboard.press('Escape');await expect(launcher).toBeFocused();
});

test('compact settings retain navigation and close action in both themes',async({page})=>{
  await page.setViewportSize({width:860,height:650});await page.goto('/?preview=1');await page.getByRole('button',{name:/Settings/}).click();
  const dialog=page.getByRole('dialog',{name:'Settings',exact:true});
  for(const theme of ['light','dark']){
    await page.getByRole('tab',{name:'Appearance',exact:true}).click();await page.getByLabel('Appearance',{exact:true}).selectOption(theme);
    await page.getByRole('tab',{name:'Providers & keys',exact:true}).click();
    await expect(dialog.getByRole('button',{name:'Close settings',exact:true})).toBeInViewport();
    await expect(dialog.getByRole('tab',{name:'About',exact:true})).toBeInViewport();
    expect(await dialog.evaluate(node=>node.scrollWidth<=node.clientWidth+1)).toBe(true);
    await page.screenshot({path:`../../.runtime/settings-providers-${theme}.png`});
  }
});
