import { test, expect } from '@playwright/test';

test('chat-first shell keeps setup out of navigation and restores keyboard focus from Settings', async ({page}) => {
  await page.goto('/?preview=1');
  await expect(page.getByRole('textbox',{name:'Coding task',exact:true})).toBeVisible();
  await expect(page.locator('.inspector')).toHaveCount(0);
  await expect(page.locator('.sidebar')).not.toContainText('Activate runtime');
  const settings=page.getByRole('button',{name:/Settings/});
  await settings.click();
  const dialog=page.getByRole('dialog',{name:'Settings',exact:true});
  await expect(dialog).toBeVisible();
  await dialog.getByRole('tab',{name:'Project access',exact:true}).click();
  await expect(dialog.getByRole('button',{name:'Prepare source and tests',exact:true})).toBeEnabled();
  await dialog.getByRole('tab',{name:'Appearance',exact:true}).click();
  await expect(dialog.getByLabel('Appearance',{exact:true})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(settings).toBeFocused();
  await page.getByRole('button',{name:/Inspector/}).click();
  await expect(page.getByRole('tab',{name:'Changes',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Close details panel',exact:true}).click();
  await expect(page.locator('.inspector')).toHaveCount(0);
});

test('inline activity opens reviewed file navigation without widening authority', async ({page}) => {
  await page.goto('/?preview=1');
  await page.getByLabel('Coding task',{exact:true}).fill('Implement a useful reusable feature');
  await page.getByRole('button',{name:'Start task',exact:false}).click();
  const activity=page.getByLabel('Current task activity');
  await expect(activity).toContainText('Proposal ready for review');
  await expect(activity.locator('.activity-orb')).toHaveCSS('animation-name','none');
  await activity.getByRole('button',{name:'Review changes',exact:true}).click();
  await expect(page.getByRole('navigation',{name:'Changed files',exact:true}).getByRole('button',{name:'Modified src/runner.ts',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Accept proposal and run protected tests'})).toBeDisabled();
  await expect(page.locator('.removed')).toContainText('timeout = 0');
  await expect(page.locator('.added')).toContainText('timeout = 30_000');
  await page.emulateMedia({reducedMotion:'reduce'});
  await expect(activity.locator('.activity-orb')).toHaveCSS('animation-name','none');
});

test('light/dark shell fits compact Windows size and captures actual layout', async ({page}) => {
  await page.setViewportSize({width:1000,height:760});
  await page.goto('/?preview=1');
  for(const theme of ['light','dark']) {
    await page.getByRole('button',{name:/Settings/}).click();
    await page.getByLabel('Appearance',{exact:true}).selectOption(theme);
    await page.getByRole('button',{name:'Close settings',exact:true}).click();
    expect(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--brand-accent').trim())).toBe(theme==='light'?'#2563eb':'#60a5fa');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    const composer=await page.getByRole('button',{name:'Start task',exact:false}).boundingBox();
    expect(composer!.y+composer!.height).toBeLessThan(760);
    await page.screenshot({path:'.results/shell-'+theme+'.png'});
  }
});
