import {test,expect} from '@playwright/test';
const seed={chat:'session',project:'project',run_id:'c'.repeat(32),goal_id:'a'.repeat(32),request_id:'d'.repeat(32),objective:'Inspect the test runner',model:'fixture',state:'waiting_change_review',reason:'proposal_requires_review',rounds_reserved:1,maximum_rounds:3,model_calls_reserved:3,maximum_model_calls:12,deadline:1900000000,turn_id:'e'.repeat(32),proposal_ids:['f'.repeat(32)],verification:[{proposal_id:'f'.repeat(32),state:'passed',source_delivery:'delivered',source_current:true}],source_writes:false,acceptance_state:'unverified',scope:'goal_investigation'};
for(const lost of [false,true])test(`owner accepts delivered outcome with explicit criteria${lost?' and recovers lost response':''}`,async({page})=>{
 await page.addInitScript(value=>localStorage.setItem('fixture.goal-runs',JSON.stringify({session:value})),seed);
 await page.goto('/?preview=1&goalWorkflow=1'+(lost?'&goalOutcomeLost=1':''));
 const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await panel.getByRole('button',{name:'Review goal outcome',exact:true}).click();
 const accept=panel.getByRole('button',{name:'Accept reviewed outcome',exact:true});await expect(accept).toBeDisabled();
 await panel.getByRole('checkbox',{name:'Required independent checks pass'}).check();await expect(accept).toBeDisabled();
 await panel.getByRole('checkbox',{name:'I accept this outcome based on my review'}).check();await accept.click();
 if(lost){await expect(panel).toContainText('Saved outcome acceptance needs confirmation');await panel.getByRole('button',{name:'Check saved approval',exact:true}).click();}
 await expect(panel).toContainText('Owner accepted outcome');await expect(panel.getByRole('button',{name:/Stop goal|Resume goal|Review goal outcome/})).toHaveCount(0);
 expect(await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'))).toHaveLength(1);
 await page.screenshot({path:`../../.results/goal-outcome${lost?'-recovered':''}.png`,fullPage:true});
});
test('test pass without current source delivery cannot offer outcome acceptance',async({page})=>{
 await page.addInitScript(value=>localStorage.setItem('fixture.goal-runs',JSON.stringify({session:{...value,verification:[{...value.verification[0],source_current:false}]}})),seed);
 await page.goto('/?preview=1&goalWorkflow=1');const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await expect(panel).toContainText('Source has changed since delivery');await expect(panel.getByRole('button',{name:'Review goal outcome',exact:true})).toHaveCount(0);
});
