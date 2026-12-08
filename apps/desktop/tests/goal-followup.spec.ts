import {test,expect,type Page} from '@playwright/test';
const seed={chat:'session',project:'project',run_id:'c'.repeat(32),goal_id:'a'.repeat(32),request_id:'d'.repeat(32),objective:'Fix the test runner',model:'fixture',state:'waiting_change_review',reason:'proposal_requires_review',rounds_reserved:1,maximum_rounds:3,model_calls_reserved:3,maximum_model_calls:12,deadline:1900000000,turn_id:'e'.repeat(32),proposal_ids:['f'.repeat(32)],verification:[{proposal_id:'f'.repeat(32),state:'failed',source_delivery:'not_requested',source_current:null}],source_writes:false,acceptance_state:'unverified',scope:'goal_investigation'};
async function open(page:Page,suffix=''){
 await page.addInitScript(value=>{localStorage.removeItem('skyra-code.task-mode.v1');if(!localStorage.getItem('fixture.goal-runs'))localStorage.setItem('fixture.goal-runs',JSON.stringify({session:value}));},seed);
 await page.goto('/?preview=1&goalWorkflow=1'+suffix);const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();return panel;
}
async function consent(panel:import('@playwright/test').Locator){
 await panel.getByRole('button',{name:'Review failure investigation',exact:true}).click();
 await expect(panel.getByRole('button',{name:'Investigate failure',exact:true})).toBeDisabled();
 await expect(panel).toContainText('up to 8 remaining calls');
 await panel.getByLabel('Allow remaining goal calls for this investigation').check();
 await panel.getByRole('button',{name:'Investigate failure',exact:true}).click();
}
test('failed verification can continue only with explicit remaining-allowance consent',async({page})=>{
 const panel=await open(page);await consent(panel);
 await expect(panel).toContainText('Investigating · 2/3 rounds');await expect(panel).toContainText('Acceptance unverified');
 await expect(page.getByRole('dialog')).toHaveCount(0);
 await page.screenshot({path:'../../.results/goal-failure-followup.png',fullPage:true});
});
test('lost failure continuation is resolved read-only after remount without a duplicate confirm',async({page})=>{
 let panel=await open(page,'&goalFollowupLost=1');await consent(panel);await expect(panel).toContainText('needs confirmation');
 await page.reload();panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await panel.getByRole('button',{name:'Check saved approval',exact:true}).click();
 await expect(panel).toContainText('Investigating · 2/3 rounds');
 expect(await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]').filter((event:{path:string})=>event.path.endsWith('/followup/confirm')).length)).toBe(1);
});
