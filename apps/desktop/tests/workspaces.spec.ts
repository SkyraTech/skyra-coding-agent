import {test,expect} from '@playwright/test';

test('folder opens a chat with one action and no setup wizard',async({page})=>{
 await page.goto('/?preview=1');
 await page.getByRole('button',{name:'Open project folder'}).click();
 await page.getByRole('button',{name:'Browse…',exact:true}).click();
 await expect(page.getByLabel('Project name',{exact:true})).toHaveValue('skyra-demo');
 await page.getByLabel('Project name',{exact:true}).fill('Skyra Demo');
 await page.getByRole('button',{name:'Open project',exact:true}).click();
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await expect(page.getByRole('button',{name:'Switch project',exact:true})).toContainText('Skyra Demo');
 await expect(page.locator('.session-item')).toHaveCount(1);
 await expect(page.getByText('Finish coding setup',{exact:true})).not.toBeVisible();
 expect(await page.evaluate(()=>localStorage.getItem('skyra-code.workspace-intent.v1'))).toBeNull();
});

test('interrupted opening resumes its exact saved request without editing or a second review',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem('skyra-code.workspace-intent.v1',JSON.stringify({requestId:'saved-owner-intent',review:{directory:'C:\\Projects\\recovered',name:'Recovered demo',sha256:'a'.repeat(64),existingProject:null}})));
 await page.goto('/?preview=1');
 await expect(page.getByRole('dialog')).toContainText('Opening was interrupted');
 await expect(page.getByLabel('Project folder',{exact:true})).toBeDisabled();
 await page.getByRole('button',{name:'Continue opening',exact:true}).click();
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await expect(page.getByRole('button',{name:'Switch project',exact:true})).toContainText('Recovered demo');
});

test('damaged pending request is preserved and cannot be overwritten',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem('skyra-code.workspace-intent.v1','broken-json'));
 await page.goto('/?preview=1');
 await expect(page.getByRole('dialog').getByRole('alert')).toBeVisible();
 await expect(page.getByRole('button',{name:'Open project',exact:true})).toBeDisabled();
 expect(await page.evaluate(()=>localStorage.getItem('skyra-code.workspace-intent.v1'))).toBe('broken-json');
});

test('compact folder dialog has visible actions and no technical wizard in both themes',async({page})=>{
 await page.setViewportSize({width:820,height:650});
 for(const theme of ['light','dark']){
  await page.goto('/?preview=1');
  await page.evaluate(value=>{localStorage.setItem('skyra.appearance.v1',value);document.documentElement.dataset.theme=value;},theme);
  await page.getByRole('button',{name:'Switch project',exact:true}).click();
  await page.getByRole('button',{name:'Browse for a project folder',exact:false}).click();
  await page.getByRole('button',{name:'Browse…',exact:true}).click();
  await expect(page.getByRole('button',{name:'Open project',exact:true})).toBeInViewport();
  await expect(page.getByText('Folder identity details',{exact:true})).not.toBeVisible();
  await expect(page.getByRole('dialog').getByRole('checkbox')).not.toBeVisible();
  await page.screenshot({path:`test-results/simple-folder-${theme}.png`});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).not.toBeVisible();
 }
});

test('pasted folder derives its name before editing and keeps a custom name',async({page})=>{
 await page.goto('/?preview=1');
 await page.getByRole('button',{name:'Open project folder'}).click();
 const folder=page.getByLabel('Project folder',{exact:true}),name=page.getByLabel('Project name',{exact:true});
 await folder.fill('C:\\Projects\\first');await expect(name).toHaveValue('first');
 await name.fill('My project');await folder.fill('C:\\Projects\\second');await expect(name).toHaveValue('My project');
 await name.press('Enter');
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await expect(page.getByRole('button',{name:'Switch project',exact:true})).toContainText('My project');
});

test('first task explains missing execution support without unexpectedly opening access setup',async({page})=>{
 await page.goto('/?preview=1');
 await page.getByRole('button',{name:'Open project folder'}).click();
 await page.getByRole('button',{name:'Browse…',exact:true}).click();
 await page.getByRole('button',{name:'Open project',exact:true}).click();
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await page.getByLabel('Coding task',{exact:true}).fill('Inspect this project');
 await page.getByRole('button',{name:'Start task',exact:true}).click();
 await expect(page.getByRole('alert')).toContainText('coding execution is not configured yet');
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await page.getByRole('button',{name:'Project settings',exact:true}).click();
 await expect(page.getByRole('tab',{name:'Project access',exact:true})).toHaveAttribute('aria-selected','true');
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Inspect this project');
});
