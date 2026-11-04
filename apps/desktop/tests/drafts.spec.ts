import {test,expect,type Page} from '@playwright/test';
async function project(page:Page,name:string){
  await page.getByRole('button',{name:'Switch project',exact:true}).click();
  await page.getByRole('navigation',{name:'Projects'}).getByRole('button',{name:new RegExp(name)}).click();
}

test('project chooser supports Ctrl K and keeps the Settings footer visible',async({page})=>{
  await page.setViewportSize({width:820,height:650});
  await page.goto('/?preview=1');
  await expect(page.getByRole('button',{name:'Switch project',exact:true})).toContainText('Skyra E2E Suite');
  await expect(page.getByRole('navigation',{name:'Projects'})).toHaveCount(0);
  await page.keyboard.press('Control+k');
  await expect(page.getByLabel('Find project',{exact:true})).toBeFocused();
  await page.getByLabel('Find project',{exact:true}).fill('Internal');
  await expect(page.getByRole('navigation',{name:'Projects'})).not.toContainText('Skyra E2E Suite');
  await page.getByRole('navigation',{name:'Projects'}).getByRole('button',{name:/Internal product lab/}).click();
  await expect(page.getByRole('button',{name:'Switch project',exact:true})).toContainText('Internal product lab');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  const settings=await page.getByRole('button',{name:/Settings/}).boundingBox();
  expect(settings!.y+settings!.height).toBeLessThan(650);
});

test('per-chat drafts survive switching sessions, projects and reloading without submission',async({page})=>{
  await page.goto('/?preview=1&extraChat=1');
  const field=page.getByLabel('Coding task',{exact:true});
  await field.fill('First chat draft');
  await page.getByRole('navigation',{name:'Sessions'}).locator('.session-item').filter({hasText:'New chat'}).click();
  await expect(field).toHaveValue('');
  await field.fill('Second chat draft');
  await page.reload();
  await expect(field).toHaveValue('Second chat draft');
  await page.getByRole('navigation',{name:'Sessions'}).locator('.session-item').filter({hasText:'Build the reusable'}).click();
  await expect(field).toHaveValue('First chat draft');
  await project(page,'Internal product lab');
  await field.fill('Other project draft');
  await project(page,'Skyra E2E Suite');
  await expect(field).toHaveValue('First chat draft');
  expect(await page.evaluate(()=>Object.keys(localStorage).filter(key=>key.startsWith('skyra-code.pending.v1:')))).toEqual([]);
});

test('invalid drafts block new submission until explicitly discarded',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('skyra-code.draft.v1:project:session','{broken'));
  await page.goto('/?preview=1');
  await expect(page.getByRole('alert')).toContainText('Existing data was preserved');
  await expect(page.getByRole('button',{name:'Start task',exact:false})).toBeDisabled();
  expect(await page.evaluate(()=>localStorage.getItem('skyra-code.draft.v1:project:session'))).toBe('{broken');
  await page.getByRole('button',{name:'Discard draft',exact:true}).click();
  await page.getByLabel('Coding task',{exact:true}).fill('New explicit draft');
  await expect(page.getByRole('button',{name:'Start task',exact:false})).toBeEnabled();
});

test('successful admission clears only the submitted draft and preserves the request journal contract',async({page})=>{
  await page.goto('/?preview=1');
  await page.getByLabel('Coding task',{exact:true}).fill('Implement a useful E2E feature');
  await expect(page.getByText('Draft saved on this device',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Start task',exact:false}).click();
  await expect(page.getByRole('status')).toContainText('Task submitted');
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('');
  expect(await page.evaluate(()=>localStorage.getItem('skyra-code.draft.v1:project:session'))).toBeNull();
  expect(await page.evaluate(()=>localStorage.getItem('skyra-code.pending.v1:session'))).toBeNull();
});

test('another window cannot silently replace a draft that is currently being edited',async({page,context})=>{
  await page.goto('/?preview=1');
  await page.getByLabel('Coding task',{exact:true}).fill('Original local draft');
  const other=await context.newPage();
  await other.goto('/?preview=1');
  await expect(other.getByLabel('Coding task',{exact:true})).toHaveValue('Original local draft');
  await page.getByLabel('Coding task',{exact:true}).fill('Updated in the first window');
  await expect(other.getByRole('alert')).toContainText('Another window changed');
  await expect(other.getByLabel('Coding task',{exact:true})).toHaveJSProperty('readOnly',true);
  await other.getByRole('button',{name:'Load saved draft',exact:true}).click();
  await expect(other.getByLabel('Coding task',{exact:true})).toHaveValue('Updated in the first window');
  await other.getByLabel('Coding task',{exact:true}).fill('Newer second-window draft');
  await expect(page.getByRole('alert')).toContainText('Another window changed');
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Updated in the first window');
  await page.getByRole('button',{name:'Load saved draft',exact:true}).click();
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Newer second-window draft');
  await other.close();
});

test('recovering a legacy pending request preserves a separate newer draft',async({page})=>{
  await page.addInitScript(()=>{
    localStorage.setItem('skyra-code.draft.v1:project:session',JSON.stringify({version:1,project:'project',session:'session',text:'Next task draft',updated:1}));
    localStorage.setItem('skyra-code.pending.v1:session',JSON.stringify({connection:'connection',goal:'Recover original request',requestId:'persisted-original-request'}));
  });
  await page.goto('/?preview=1');
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Recover original request');
  await expect(page.getByLabel('Coding task',{exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Reconcile / retry same request',exact:false}).click();
  await expect(page.getByRole('status')).toContainText('Task submitted');
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Next task draft');
  await expect(page.getByLabel('Session transcript')).toContainText('Recover original request');
  await expect(page.getByLabel('Session transcript')).not.toContainText('Next task draft');
});

test('composer describes actual model and approved authority rather than offering fake modes',async({page})=>{
  await page.goto('/?preview=1');
  await page.getByText('Approved access details',{exact:true}).click();
  await expect(page.locator('.composer-access')).toContainText('Build');
  await expect(page.locator('.composer-access')).toContainText('Full access within approved scope');
  await expect(page.locator('.composer-access')).toContainText('Review proposed changes before testing');
  await expect(page.locator('.composer-access')).toContainText('fixture-model');
  await expect(page.getByRole("button",{name:"Select model",exact:false})).toContainText('fixture-model');
});
