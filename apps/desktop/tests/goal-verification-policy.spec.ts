import {test,expect} from '@playwright/test';
const seed={chat:'session',project:'project',run_id:'c'.repeat(32),goal_id:'a'.repeat(32),request_id:'d'.repeat(32),objective:'Inspect the test runner',model:'fixture',state:'waiting_change_review',reason:'proposal_requires_review',rounds_reserved:1,maximum_rounds:3,model_calls_reserved:3,maximum_model_calls:12,deadline:1900000000,turn_id:'e'.repeat(32),proposal_ids:['f'.repeat(32)],verification:[{proposal_id:'f'.repeat(32),state:'failed',source_delivery:'not_requested',source_current:null}],source_writes:false,acceptance_state:'unverified',scope:'goal_investigation'};
for(const lost of [false,true])test(`registered correction checks need explicit native consent${lost?' and recover without resend':''}`,async({page})=>{
 await page.addInitScript(value=>localStorage.setItem('fixture.goal-runs',JSON.stringify({session:value})),seed);
 await page.goto('/?preview=1&goalWorkflow=1'+(lost?'&goalNativePolicyLost=1&goalNativeRevokeLost=1':''));
 const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await panel.getByRole('button',{name:'Review automatic checks',exact:true}).click();
 const enable=panel.getByRole('button',{name:'Enable automatic checks',exact:true});await expect(enable).toBeDisabled();
 await expect(panel).toContainText('Runs with your Windows account');await expect(panel).toContainText('No project delivery');
 await panel.getByRole('checkbox',{name:'Allow these registered native checks on correction proposals'}).check();await enable.click();
 if(lost){await expect(panel).toContainText('Saved automatic check approval needs confirmation');await panel.getByRole('button',{name:'Check saved approval',exact:true}).click();}
 await expect(panel).toContainText('Automatic correction checks: enabled');
 await panel.getByRole('button',{name:'Turn off automatic checks',exact:true}).click();
 if(lost){await expect(panel).toContainText('Saved check revocation needs confirmation');await panel.getByRole('button',{name:'Check saved approval',exact:true}).click();}
 await expect(panel).toContainText('Automatic correction checks: revoked');
 const events=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.goal-events')||'[]'));expect(events).toHaveLength(2);expect(events.every((v:{path:string})=>v.path.includes('/verification-policy/'))).toBeTruthy();
 await expect(page.getByRole('dialog')).toHaveCount(0);await page.screenshot({path:`../../.results/goal-native-policy${lost?'-recovered':''}.png`,fullPage:true});
});
test('switching from native review to investigation clears native consent',async({page})=>{
 await page.addInitScript(value=>localStorage.setItem('fixture.goal-runs',JSON.stringify({session:value})),seed);
 await page.goto('/?preview=1&goalWorkflow=1');const panel=page.getByRole('region',{name:'Project goals',exact:true});await panel.locator('summary').click();
 await panel.getByRole('button',{name:'Review automatic checks',exact:true}).click();
 await panel.getByRole('checkbox',{name:'Allow these registered native checks on correction proposals'}).check();
 await panel.getByRole('button',{name:'Review automatic investigation',exact:true}).click();
 await expect(panel.getByRole('button',{name:'Enable automatic checks',exact:true})).toHaveCount(0);
 await expect(panel.getByRole('button',{name:'Enable automatic investigation',exact:true})).toBeDisabled();
});
