import {test,expect,type Page} from '@playwright/test';
async function open(page:Page,suffix=''){
 await page.addInitScript(()=>localStorage.removeItem('skyra-code.task-mode.v1'));
 await page.goto('/?preview=1&goalWorkflow=1'+suffix);
 await page.getByRole('button',{name:/Select model/}).click();
 await page.locator('[role=option][data-model="openai/gpt-oss-20b"]').click();
 const panel=page.getByRole('region',{name:'Project goals',exact:true});
 await panel.locator('summary').click();return panel;
}
async function start(page:Page,suffix=''){
 const panel=await open(page,suffix);await panel.getByRole('button',{name:'Review goal',exact:true}).click();
 await expect(panel.getByRole('button',{name:'Start investigation'})).toBeDisabled();
 await panel.getByLabel('Allow these bounded model calls').check();
 await panel.getByRole('button',{name:'Start investigation'}).click();return panel;
}
test('inline bounded goal consent and pause resume stop need no setup popup',async({page})=>{
 const panel=await start(page);
 await expect(panel).toContainText('Investigating · 1/3 rounds · 2/12 calls reserved');
 await expect(panel).toContainText('Acceptance unverified');await expect(page.getByRole('dialog')).toHaveCount(0);
 await page.getByRole('textbox',{name:'Coding task',exact:true}).fill('Keep this next draft.');
 await expect(page.locator('button.submit-message')).toBeDisabled();
 await panel.getByRole('button',{name:'Pause goal',exact:true}).click();await expect(panel).toContainText('Paused ·');
 await expect(page.locator('button.submit-message')).toBeEnabled();
 await panel.getByRole('button',{name:'Resume goal',exact:true}).click();await expect(panel).toContainText('Investigating ·');
 await page.screenshot({path:'../../.results/goal-workspace-light.png',fullPage:true});
 await panel.getByRole('button',{name:'Stop goal',exact:true}).click();await expect(panel).toContainText('Stopped ·');
 await expect(panel.getByRole('button',{name:'Resume goal',exact:true})).toHaveCount(0);
});
test('goal panel preserves the composer in compact dark windows',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem('skyra.appearance.v1','dark'));
 await page.setViewportSize({width:820,height:600});const panel=await start(page);
 await expect(panel.getByRole('button',{name:'Stop goal',exact:true})).toBeInViewport();
 await expect(panel.locator('summary')).toBeInViewport();
 await expect(panel.locator('summary')).toBeFocused();
 await expect(page.locator('button.submit-message')).toBeInViewport();
 await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:'../../.results/goal-workspace-compact.png',fullPage:true});
});
test('switching chats preserves background goal and isolates composer blocking',async({page})=>{
 let panel=await start(page,'&extraChat=1');
 const sessions=page.getByRole('navigation',{name:'Sessions',exact:true});
 await sessions.getByRole('button',{name:/New chat.*0 messages/}).click();
 await expect(page.locator('.breadcrumb')).toContainText('New chat');
 await page.getByRole('textbox',{name:'Coding task',exact:true}).fill('A separate draft.');
 await expect(page.getByRole('button',{name:'Send message',exact:true})).toBeEnabled();
 await sessions.getByRole('button',{name:/^Build the reusable Playwright runner/}).click();
 panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await expect(panel).toContainText('Investigating ·');
 const events=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'));
 expect(events.filter((event:{path:string})=>event.path.endsWith('/confirm'))).toHaveLength(1);
 expect(events.filter((event:{path:string})=>event.path.endsWith('/control'))).toHaveLength(0);
});
test('lost status connection preserves goal and refresh reconnects without a model-call resend',async({page})=>{
 const panel=await start(page);await page.evaluate(()=>localStorage.setItem('fixture.goal-offline','1'));
 await expect(panel).toContainText('Goal status is unavailable');
 await page.evaluate(()=>localStorage.removeItem('fixture.goal-offline'));
 await panel.getByRole('button',{name:'Refresh goals',exact:true}).click();
 await expect(panel).not.toContainText('Goal status is unavailable');await expect(panel).toContainText('Investigating ·');
 const events=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'));
 expect(events.filter((event:{path:string})=>event.path.endsWith('/confirm'))).toHaveLength(1);
});
test('lost start survives reload and read-only lookup confirms without resubmitting',async({page})=>{
 let panel=await start(page,'&goalStartLost=1');await expect(panel).toContainText('needs confirmation');
 const saved=await page.evaluate(()=>localStorage.getItem('skyra.code.goal-intent.v1.project.session'));
 await page.reload();panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 expect(await page.evaluate(()=>localStorage.getItem('skyra.code.goal-intent.v1.project.session'))).toBe(saved);
 await panel.getByRole('button',{name:'Check saved approval',exact:true}).click();
 await expect(panel.getByRole('button',{name:'Pause goal',exact:true})).toBeEnabled();
 const events=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'));
 expect(events.filter((event:{path:string})=>event.path.endsWith('/confirm'))).toHaveLength(1);
});
test('lost resume is durable and explicit stop prevents a late continuation',async({page})=>{
 let panel=await start(page,'&goalControlLost=1');await panel.getByRole('button',{name:'Pause goal',exact:true}).click();
 await panel.getByRole('button',{name:'Resume goal',exact:true}).click();await expect(panel).toContainText('needs confirmation');
 await page.reload();panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await panel.getByRole('button',{name:'Stop this goal',exact:true}).click();await expect(panel).toContainText('Stopped ·');
 expect(await page.evaluate(()=>localStorage.getItem('skyra.code.goal-intent.v1.project.session'))).toBeNull();
});
test('corrupt saved goal intent is preserved and blocks admission',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem('skyra.code.goal-intent.v1.project.session','{"PRIVATE_BROKEN":true}'));
 const panel=await open(page);await expect(panel).toContainText('unreadable and was preserved');
 await expect(panel.getByRole('button',{name:'Review goal',exact:true})).toBeDisabled();
 await expect(panel).not.toContainText('PRIVATE_BROKEN');
 expect(await page.evaluate(()=>localStorage.getItem('skyra.code.goal-intent.v1.project.session'))).toBe('{"PRIVATE_BROKEN":true}');
});
