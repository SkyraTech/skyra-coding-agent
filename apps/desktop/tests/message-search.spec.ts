import {test,expect,type Page} from '@playwright/test';
async function find(page:Page,query:string){
  await page.getByRole('button',{name:'Search messages',exact:false}).click();
  await page.getByLabel('Search message content',{exact:true}).fill(query);
  await page.getByRole('button',{name:'Search',exact:true}).click();
}

test('opens an old message with context and returns to latest without losing an unsent draft',async({page})=>{
  await page.goto('/?preview=1&longHistory=1');
  await page.getByLabel('Coding task',{exact:true}).fill('Keep this draft while searching');
  await find(page,'History message 17:');
  await expect(page.locator('.message-result')).toHaveCount(1);
  await page.locator('.message-result').click();
  await expect(page.locator('.search-match')).toContainText('History message 17:');
  await expect(page.locator('.search-match')).toBeInViewport();
  await expect(page.getByLabel('Session transcript')).not.toContainText('History message 65:');
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Keep this draft while searching');
  expect(await page.locator('.search-match').evaluate(el=>{
    const marker=document.createElement('span');marker.style.color='var(--brand-accent)';el.append(marker);
    const expected=getComputedStyle(marker).color;marker.remove();
    return getComputedStyle(el).borderTopColor===expected;
  })).toBe(true);
  await page.getByRole('button',{name:'Back to latest',exact:true}).click();
  await expect(page.getByLabel('Session transcript')).toContainText('History message 65:');
  await expect(page.locator('.search-match')).toHaveCount(0);
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Keep this draft while searching');
});

test('content search reaches an older chat outside the recent catalogue and resumes it after reload',async({page})=>{
  await page.goto('/?preview=1&olderChat=1');
  await page.getByLabel('Coding task',{exact:true}).fill('Original chat draft');
  await find(page,'unique historical needle');
  await page.locator('.message-result').click();
  await expect(page.locator('.search-match')).toContainText('Older conversation message 17');
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('');
  await page.getByLabel('Coding task',{exact:true}).fill('Older chat draft');
  await page.reload();
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Older chat draft');
  await expect(page.locator('.breadcrumb')).toContainText('Older conversation message 1');
  await page.getByRole('navigation',{name:'Sessions'}).locator('.session-item').filter({hasText:'Build the reusable'}).click();
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Original chat draft');
});

test('search pagination is explicit and snippets remain plain text',async({page})=>{
  await page.goto('/?preview=1&longHistory=1');
  await find(page,'History message');
  await expect(page.locator('.message-result')).toHaveCount(20);
  await page.getByRole('button',{name:'Load more matches',exact:true}).click();
  await expect(page.locator('.message-result')).toHaveCount(40);
  await page.getByRole('button',{name:'Close message search',exact:true}).click();
  await page.goto('/?preview=1&searchSafety=1');
  await find(page,'planning');
  await expect(page.locator('.message-result')).toContainText('<img src=x');
  await expect(page.locator('.message-search-results img')).toHaveCount(0);
  expect(await page.evaluate(()=>('searchExecuted' in window))).toBe(false);
});

test('archives and raw tool records require explicit search opt-in',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('fixture.chat-metadata',JSON.stringify({session:{title:null,pinned:false,archived:true,revision:1}})));
  await page.goto('/?preview=1');
  await find(page,'coding.submitted');
  await expect(page.getByText('No matching messages.',{exact:true})).toBeVisible();
  await page.getByLabel('Include archived chats',{exact:true}).check();
  await page.getByLabel('Include tool records',{exact:true}).check();
  await page.getByRole('button',{name:'Search',exact:true}).click();
  await expect(page.locator('.message-result')).toHaveCount(1);
  await expect(page.locator('.message-result')).toContainText('Archived');
  await page.locator('.message-result').click();
  await expect(page.locator('.search-match details')).toHaveAttribute('open','');
  await expect(page.locator('.search-match')).toContainText('coding.submitted');
});

test('submitting an explicit draft from a search view returns to current history',async({page})=>{
  await page.goto('/?preview=1&longHistory=1');
  await page.getByLabel('Coding task',{exact:true}).fill('Implement the explicitly requested feature');
  await find(page,'History message 17:');
  await page.locator('.message-result').click();
  await expect(page.locator('.search-match')).toContainText('History message 17:');
  await page.getByRole('button',{name:'Start task',exact:false}).click();
  await expect(page.getByRole('status')).toContainText('Task submitted');
  await expect(page.getByRole('button',{name:'Back to latest',exact:true})).toHaveCount(0);
  await expect(page.getByLabel('Session transcript')).toContainText('Implement the explicitly requested feature');
  await expect(page.locator('.search-match')).toHaveCount(0);
  await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('');
});
