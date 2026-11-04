import {test,expect} from '@playwright/test';

test('rename, pin, title search and archive/restore retain the conversation',async({page})=>{
  await page.goto('/?preview=1');
  const sessions=page.getByRole('navigation',{name:'Sessions',exact:true});
  await expect(sessions).toContainText('Build the reusable Playwright runner');
  await sessions.getByRole('button',{name:/Manage chat/}).click();
  await page.getByLabel('Chat title',{exact:true}).fill('Reusable runner design');
  await page.getByLabel('Pin chat',{exact:true}).check();
  await page.getByRole('button',{name:'Save chat changes',exact:true}).click();
  await expect(sessions).toContainText('Reusable runner design');
  await expect(sessions).toContainText('pinned');
  await page.reload();
  await expect(sessions).toContainText('Reusable runner design');
  await expect(page.locator('.breadcrumb')).toContainText('Reusable runner design');
  await page.getByLabel('Search chat titles',{exact:true}).fill('missing');
  await expect(page.getByText('No matching chat titles.',{exact:true})).toBeVisible();
  await page.getByLabel('Search chat titles',{exact:true}).fill('RUNNER');
  await expect(sessions).toContainText('Reusable runner design');
  await sessions.getByRole('button',{name:/Manage chat/}).click();
  await page.getByLabel('Archived chat',{exact:true}).check();
  await page.getByRole('button',{name:'Save chat changes',exact:true}).click();
  await expect(sessions).not.toContainText('Reusable runner design');
  await expect(page.getByLabel('Session transcript')).toContainText('Build the reusable Playwright runner');
  await page.getByLabel('Show archived chats',{exact:true}).check();
  await expect(sessions).toContainText('Reusable runner design');
  await sessions.getByRole('button',{name:/Manage chat/}).click();
  await page.getByLabel('Archived chat',{exact:true}).uncheck();
  await page.getByRole('button',{name:'Use automatic title',exact:true}).click();
  await page.getByRole('button',{name:'Save chat changes',exact:true}).click();
  await page.getByLabel('Show archived chats',{exact:true}).uncheck();
  await expect(sessions).toContainText('Build the reusable Playwright runner');
});

test('lost metadata response retries the same persisted intent after reload',async({page})=>{
  await page.goto('/?preview=1&lostChatEdit=1');
  const manage=()=>page.getByRole('navigation',{name:'Sessions'}).getByRole('button',{name:/Manage chat/});
  await manage().click();
  await page.getByLabel('Chat title',{exact:true}).fill('Recovered chat');
  await page.getByRole('button',{name:'Save chat changes',exact:true}).click();
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('Outcome uncertain');
  const original=await page.evaluate(()=>localStorage.getItem('skyra-code.chat-edit.v1:session'));
  expect(original).not.toBeNull();
  await page.reload();
  await manage().click();
  await expect(page.getByLabel('Chat title',{exact:true})).toBeDisabled();
  await expect(page.getByLabel('Chat title',{exact:true})).toHaveValue('Recovered chat');
  await page.getByRole('button',{name:'Retry saved chat edit',exact:true}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(await page.evaluate(()=>localStorage.getItem('skyra-code.chat-edit.v1:session'))).toBeNull();
  expect(await page.evaluate(()=>Object.keys(JSON.parse(localStorage.getItem('fixture.chat-requests')||'{}')).length)).toBe(1);
});

test('invalid saved metadata edit is preserved and cannot replace an unknown request',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('skyra-code.chat-edit.v1:session','{broken'));
  await page.goto('/?preview=1');
  await page.getByRole('navigation',{name:'Sessions'}).getByRole('button',{name:/Manage chat/}).click();
  await expect(page.getByRole('alert')).toContainText('existing data was preserved');
  await expect(page.getByRole('button',{name:'Save chat changes',exact:true})).toBeDisabled();
  expect(await page.evaluate(()=>localStorage.getItem('skyra-code.chat-edit.v1:session'))).toBe('{broken');
});

test('server-valid emoji titles remain recoverable after an interrupted metadata edit',async({page})=>{
  await page.addInitScript(()=>{
    if(!localStorage.getItem('fixture.chat-metadata'))localStorage.setItem('fixture.chat-metadata',JSON.stringify({session:{title:'😀'.repeat(120),pinned:false,archived:false,revision:0}}));
  });
  await page.goto('/?preview=1&lostChatEdit=1');
  const manage=()=>page.getByRole('navigation',{name:'Sessions'}).getByRole('button',{name:/Manage chat/});
  await manage().click();
  await expect(page.getByLabel('Chat title',{exact:true})).toHaveValue('😀'.repeat(120));
  await page.getByLabel('Pin chat',{exact:true}).check();
  await page.getByRole('button',{name:'Save chat changes',exact:true}).click();
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('Outcome uncertain');
  await page.reload();
  await manage().click();
  await expect(page.getByRole('button',{name:'Retry saved chat edit',exact:true})).toBeEnabled();
  await page.getByRole('button',{name:'Retry saved chat edit',exact:true}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});
