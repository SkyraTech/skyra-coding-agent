import {test,expect} from '@playwright/test';
const seed={chat:'session',project:'project',run_id:'c'.repeat(32),goal_id:'a'.repeat(32),request_id:'d'.repeat(32),objective:'Inspect the test runner',model:'fixture',state:'waiting_change_review',reason:'proposal_requires_review',rounds_reserved:1,maximum_rounds:3,model_calls_reserved:3,maximum_model_calls:12,deadline:1900000000,turn_id:'e'.repeat(32),proposal_ids:['f'.repeat(32)],verification:[{proposal_id:'f'.repeat(32),state:'failed',source_delivery:'not_requested',source_current:null}],source_writes:false,acceptance_state:'unverified',scope:'goal_investigation'};
for(const lost of [false,true])test(`inline failure policy is opt-in and revocable${lost?' with uncertain-response recovery':''}`,async({page})=>{
 await page.addInitScript(value=>localStorage.setItem('fixture.goal-runs',JSON.stringify({session:value})),seed);
 await page.goto('/?preview=1&goalWorkflow=1'+(lost?'&goalPolicyLost=1&goalPolicyRevokeLost=1':''));
 const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await panel.getByRole('button',{name:'Review automatic investigation',exact:true}).click();
 const enable=panel.getByRole('button',{name:'Enable automatic investigation',exact:true});await expect(enable).toBeDisabled();
 await expect(panel).toContainText('At most 8 remaining calls');await panel.getByRole('checkbox',{name:'Allow automatic investigation within the remaining goal allowance'}).check();await enable.click();
 if(lost){await expect(panel).toContainText('Saved automatic investigation approval needs confirmation');await panel.getByRole('button',{name:'Check saved approval',exact:true}).click();}
 await expect(panel).toContainText('Automatic failure investigation: enabled');await expect(panel.getByRole('button',{name:'Review failure investigation',exact:true})).toHaveCount(0);
 await panel.getByRole('button',{name:'Turn off automatic investigation',exact:true}).click();
 if(lost){await expect(panel).toContainText('Saved policy revocation needs confirmation');await panel.getByRole('button',{name:'Check saved approval',exact:true}).click();}
 await expect(panel).toContainText('Automatic failure investigation: revoked');await expect(panel.getByRole('button',{name:'Review failure investigation',exact:true})).toBeVisible();
 const events=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'));expect(events).toHaveLength(2);
 expect(events.every((e:{path:string})=>/failure-policy\/(confirm|revoke)$/.test(e.path))).toBeTruthy();
 await expect(page.getByRole('dialog')).toHaveCount(0);await page.screenshot({path:`../../.results/goal-failure-policy${lost?'-recovered':''}.png`,fullPage:true});
});

test('Stop resolves an uncertain policy approval without resending it',async({page})=>{
 await page.addInitScript(value=>localStorage.setItem('fixture.goal-runs',JSON.stringify({session:value})),seed);
 await page.goto('/?preview=1&goalWorkflow=1&goalPolicyLost=1');
 const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await panel.getByRole('button',{name:'Review automatic investigation',exact:true}).click();
 await panel.getByRole('checkbox',{name:'Allow automatic investigation within the remaining goal allowance'}).check();
 await panel.getByRole('button',{name:'Enable automatic investigation',exact:true}).click();
 await expect(panel).toContainText('Saved automatic investigation approval needs confirmation');
 await panel.getByRole('button',{name:'Stop this goal',exact:true}).click();
 await expect(panel.getByRole('status').first()).toContainText('Stopped');
 const events=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'));
 expect(events).toHaveLength(2);expect(events[1].action).toBe('stop');
 expect(await page.evaluate(()=>localStorage.getItem('skyra.code.goal-intent.v1.project.session'))).toBeNull();
});
