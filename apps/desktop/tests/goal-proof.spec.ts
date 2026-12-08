import {test,expect} from '@playwright/test';
const seed={chat:'session',project:'project',run_id:'c'.repeat(32),goal_id:'a'.repeat(32),request_id:'d'.repeat(32),objective:'Inspect the test runner',model:'fixture',state:'waiting_change_review',reason:'proposal_requires_review',rounds_reserved:1,maximum_rounds:3,model_calls_reserved:3,maximum_model_calls:12,deadline:1900000000,turn_id:'e'.repeat(32),proposal_ids:['f'.repeat(32)],source_writes:false,acceptance_state:'unverified',scope:'goal_investigation'};
test('goal displays snapshot success separately from acceptance and source delivery',async({page})=>{
 await page.addInitScript(value=>{localStorage.setItem('fixture.goal-runs',JSON.stringify({session:{...value,verification:[{proposal_id:'f'.repeat(32),state:'passed',source_delivery:'not_requested',source_current:null,raw_output:'PRIVATE_DIAGNOSTIC'}]}}));},seed);
 await page.goto('/?preview=1&goalWorkflow=1');const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await expect(panel).toContainText('Snapshot checks passed');await expect(panel).toContainText('Project files not delivered');
 await expect(panel).toContainText('Acceptance unverified');await expect(panel).not.toContainText('PRIVATE_DIAGNOSTIC');
 expect(await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'))).toHaveLength(0);
 await page.screenshot({path:'../../.results/goal-verification-proof.png',fullPage:true});
});
test('pending verification is followed with reads even after the goal is stopped',async({page})=>{
 await page.addInitScript(value=>localStorage.setItem('fixture.goal-runs',JSON.stringify({session:{...value,state:'stopped',reason:'owner_stopped',verification:[{proposal_id:'f'.repeat(32),state:'pending',source_delivery:'not_requested',source_current:null}]}})),seed);
 await page.goto('/?preview=1&goalWorkflow=1');const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await expect(panel).toContainText('Verification pending');
 await page.evaluate(()=>{const store=JSON.parse(localStorage.getItem('fixture.goal-runs')!);store.session.verification[0].state='passed';localStorage.setItem('fixture.goal-runs',JSON.stringify(store));});
 await expect(panel).toContainText('Snapshot checks passed');await expect(panel).toContainText('Stopped');
 expect(await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'))).toHaveLength(0);
});
test('unconfirmed evidence and source reconciliation do not become goal success',async({page})=>{
 await page.addInitScript(value=>localStorage.setItem('fixture.goal-runs',JSON.stringify({session:{...value,verification:[{proposal_id:'f'.repeat(32),state:'unconfirmed',source_delivery:'reconciliation_required',source_current:null}]}})),seed);
 await page.goto('/?preview=1&goalWorkflow=1');const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await expect(panel).toContainText('Verification integrity unconfirmed');await expect(panel).toContainText('Source effect needs reconciliation');
 await expect(panel).not.toContainText('Snapshot checks passed');await expect(panel).toContainText('Acceptance unverified');
 await expect(panel.getByRole('button',{name:/force|deliver|approve/i})).toHaveCount(0);
});

test('a waiting approved goal follows host recovery using reads only',async({page})=>{
 await page.addInitScript(value=>localStorage.setItem('fixture.goal-runs',JSON.stringify({session:{...value,state:'ready_to_continue',reason:'not_dispatched',proposal_ids:[],verification:[]}})),seed);
 await page.goto('/?preview=1&goalWorkflow=1');const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await expect(panel).toContainText('Ready to continue');
 await page.evaluate(()=>{const store=JSON.parse(localStorage.getItem('fixture.goal-runs')!);store.session.state='running';store.session.reason='generation_active';localStorage.setItem('fixture.goal-runs',JSON.stringify(store));});
 await expect(panel).toContainText('Investigating');
 expect(await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'))).toHaveLength(0);
});
