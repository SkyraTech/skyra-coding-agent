import {test,expect,type Page} from '@playwright/test';
const proposal='b'.repeat(32);
async function open(page:Page,extra=''){
 await page.addInitScript(()=>{
  localStorage.removeItem('skyra-code.task-mode.v1');
  localStorage.setItem('fixture.normal-messages',JSON.stringify({session:[
   {id:1,role:'user',content:'Propose and verify the synthetic count change.'},
   {id:2,role:'tool',content:JSON.stringify({kind:'coding.investigation_result',action:'change',turn_id:'a'.repeat(32),round:2,
    result:{turn_id:'a'.repeat(32),proposal_id:'b'.repeat(32),path:'src/feature.ts',state:'proposed',applied:false,tests_run:false,
     source_sha256:'c'.repeat(64),proposed_sha256:'d'.repeat(64),before:'export const count = 1;',after:'export const count = 2;'}})},
   {id:3,role:'assistant',content:'A proposed change is ready for review. Project files have not been updated.'}
  ]}));
 });
 await page.goto('/?preview=1&verification=1'+extra);await expand(page);
}
async function expand(page:Page){
 await page.locator('details.activity-group > summary').click();
 await page.locator('[data-message-id="2"] > div > details > summary').click();
}
const region=(page:Page)=>page.getByRole('region',{name:'Change verification',exact:true});
async function approve(page:Page){
 await region(page).getByRole('button',{name:'Review verification',exact:true}).click();
 const button=region(page).getByRole('button',{name:'Approve and queue verification',exact:true});
 await expect(button).toBeDisabled();
 await region(page).getByRole('checkbox',{name:/Allow native verification/}).check();await button.click();
}
const source=(page:Page)=>page.getByRole('region',{name:'Project-file delivery',exact:true});
async function sourceReview(page:Page,extra=''){
 await open(page,'&verificationComplete=1'+extra);await approve(page);
 await source(page).getByRole('button',{name:'Review project-file delivery',exact:true}).click();
 await expect(source(page).getByRole('button',{name:'Approve project-file delivery',exact:true})).toBeDisabled();
 await source(page).getByRole('checkbox',{name:'Allow this verified change to update my project file',exact:true}).check();
}
async function recoveryReview(page:Page,extra=''){
 await sourceReview(page,'&sourcePartial=1'+extra);
 await source(page).getByRole('button',{name:'Approve project-file delivery',exact:true}).click();
 await expect(source(page)).toContainText('Source delivery needs reconciliation');
 await source(page).getByRole('button',{name:'Inspect delivery recovery',exact:true}).click();
}

test('recovery verifies tested source while retaining the failed attempt without writes',async({page})=>{
 await recoveryReview(page);
 const recovery=page.getByRole('region',{name:'Delivery recovery',exact:true});
 await expect(recovery).toContainText('Source matches the tested version');
 await expect(recovery).toContainText('original backup match');
 const confirm=recovery.getByRole('button',{name:'Confirm recovery observation',exact:true});await expect(confirm).toBeDisabled();
 await recovery.getByRole('checkbox',{name:'Record this verified recovery observation',exact:true}).check();await confirm.click();
 await expect(source(page)).toContainText('Tested source verified during recovery');
 await expect(source(page)).toContainText('original attempt remains failed');
 await expect(source(page)).toContainText('did not write project files');
 expect(await page.evaluate(()=>localStorage.getItem('fixture.source-confirms'))).toBe('1');
 expect(await page.evaluate(()=>localStorage.getItem('fixture.recovery-confirms'))).toBe('1');
 await page.screenshot({path:'../../.results/delivery-recovery-light.png',fullPage:true});
 await page.evaluate(()=>document.documentElement.dataset.theme='dark');
 await page.screenshot({path:'../../.results/delivery-recovery-dark.png',fullPage:true});
});

test('baseline recovery is not displayed as a completed delivery',async({page})=>{
 await recoveryReview(page,'&recoveryBaseline=1');
 const recovery=page.getByRole('region',{name:'Delivery recovery',exact:true});
 await expect(recovery).toContainText('Source matches the recorded baseline');
 await recovery.getByRole('checkbox',{name:'Record this verified recovery observation',exact:true}).check();
 await recovery.getByRole('button',{name:'Confirm recovery observation',exact:true}).click();
 await expect(source(page)).toContainText('Baseline source verified during recovery');
 await expect(source(page)).toContainText('not a completed delivery');
 await expect(source(page)).not.toContainText('delivered file still matches');
});

test('lost recovery response is restored after reload without another observation request',async({page})=>{
 await recoveryReview(page,'&recoveryLost=1');
 const recovery=page.getByRole('region',{name:'Delivery recovery',exact:true});
 await recovery.getByRole('checkbox',{name:'Record this verified recovery observation',exact:true}).check();
 await recovery.getByRole('button',{name:'Confirm recovery observation',exact:true}).click();
 await expect(recovery.getByRole('button',{name:'Check saved recovery',exact:true})).toBeVisible();
 const key=`skyra.code.recovery-intent.v1.session.${proposal}`;expect(await page.evaluate(key=>localStorage.getItem(key),key)).not.toBeNull();
 await page.reload();await expand(page);await region(page).getByRole('button',{name:'Review verification',exact:true}).click();
 await expect(source(page)).toContainText('Tested source verified during recovery');
 expect(await page.evaluate(key=>localStorage.getItem(key),key)).toBeNull();
 expect(await page.evaluate(()=>localStorage.getItem('fixture.recovery-confirms'))).toBe('1');
});

test('unverifiable recovery has no force or write action',async({page})=>{
 await recoveryReview(page,'&recoveryBlocked=1');
 const recovery=page.getByRole('region',{name:'Delivery recovery',exact:true});
 await expect(recovery).toContainText('journal or backup could not be verified');
 await expect(recovery.getByRole('checkbox')).toHaveCount(0);
 await expect(recovery.getByRole('button',{name:'Confirm recovery observation',exact:true})).toHaveCount(0);
 expect(await page.evaluate(()=>localStorage.getItem('fixture.recovery-confirms'))).toBeNull();
});

test('unreadable recovery intent is preserved and cannot create a fresh observation',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem(`skyra.code.recovery-intent.v1.session.${'b'.repeat(32)}`,'{invalid'));
 await sourceReview(page,'&sourcePartial=1');await source(page).getByRole('button',{name:'Approve project-file delivery',exact:true}).click();
 const recovery=page.getByRole('region',{name:'Delivery recovery',exact:true});
 await expect(recovery).toContainText('saved recovery intent is unreadable');
 await recovery.getByRole('button',{name:'Check existing recovery',exact:true}).click();
 await expect(recovery.getByRole('button',{name:'Confirm recovery observation',exact:true})).toHaveCount(0);
 expect(await page.evaluate(()=>localStorage.getItem('fixture.recovery-confirms'))).toBeNull();
});

test('recovery chat history describes the observation without private journal details or actions',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem('fixture.normal-messages',JSON.stringify({session:[
  {id:1,role:'user',content:'Review the saved recovery observation.'},
  {id:2,role:'tool',content:JSON.stringify({kind:'coding.source_delivery_reconciled',proposal_id:'a'.repeat(32),request_id:'b'.repeat(32),recovery_id:'c'.repeat(32),review_sha256:'d'.repeat(64),plan:{classification:'baseline_version',scope:'delivery_observation',source_writes:false,raw_journal:'PRIVATE_BACKUP'}})},
  {id:3,role:'assistant',content:'The recovery observation was recorded.'}
 ]})));
 await page.goto('/?preview=1');await page.locator('details.activity-group > summary').click();
 const entry=page.locator('[data-message-id="2"]');
 await expect(entry).toContainText('Baseline recovery recorded');await expect(entry).toContainText('not completed delivery');
 await expect(entry).not.toContainText('PRIVATE_BACKUP');await expect(entry.getByRole('button')).toHaveCount(0);await expect(entry.locator('pre')).toHaveCount(0);
});

test('separate source review records exact delivery with no commit or deployment',async({page})=>{
 await sourceReview(page,'&sourceComplete=1');
 await expect(source(page)).toContainText('also grants write access');
 await source(page).getByRole('button',{name:'Approve project-file delivery',exact:true}).click();
 await expect(source(page)).toContainText('Project-file delivery recorded');
 await expect(source(page)).toContainText('src/feature.ts');
 await expect(source(page)).toContainText('still matches the tested version');
 await expect(source(page)).toContainText('does not stage, commit, push or deploy');
 await expect(region(page)).not.toContainText('Project files have not been updated by this workflow.');
 await page.screenshot({path:'../../.results/project-delivery-light.png',fullPage:true});
 await page.evaluate(()=>document.documentElement.dataset.theme='dark');
 await page.screenshot({path:'../../.results/project-delivery-dark.png',fullPage:true});
 expect(await page.evaluate(()=>localStorage.getItem('fixture.source-confirms'))).toBe('1');
});

test('source admission lost response recovers after reload without another write request',async({page})=>{
 await sourceReview(page,'&sourceLost=1');await source(page).getByRole('button',{name:'Approve project-file delivery',exact:true}).click();
 const key=`skyra.code.source-intent.v1.session.${proposal}`;
 await expect(source(page).getByRole('button',{name:'Check saved source approval',exact:true})).toBeVisible();
 expect(await page.evaluate(key=>localStorage.getItem(key),key)).not.toBeNull();
 await page.reload();await expand(page);await region(page).getByRole('button',{name:'Review verification',exact:true}).click();
 await expect(source(page)).toContainText('Source delivery: queued');
 expect(await page.evaluate(key=>localStorage.getItem(key),key)).toBeNull();
 expect(await page.evaluate(()=>localStorage.getItem('fixture.source-confirms'))).toBe('1');
});

test('source Ask mode waits for the queued action approval and can be cancelled',async({page})=>{
 await sourceReview(page,'&sourceAsk=1');await source(page).getByRole('button',{name:'Approve project-file delivery',exact:true}).click();
 await expect(source(page)).toContainText('Source delivery: waiting approval');
 await source(page).getByRole('button',{name:'Cancel source delivery',exact:true}).click();
 await expect(source(page)).toContainText('Source delivery cancelled');
 await expect(source(page).getByRole('button',{name:'Approve queued source write',exact:true})).toHaveCount(0);
});

test('partial or unknown source effects require reconciliation without retry',async({page})=>{
 await sourceReview(page,'&sourcePartial=1');await source(page).getByRole('button',{name:'Approve project-file delivery',exact:true}).click();
 await expect(source(page)).toContainText('Source delivery needs reconciliation');
 await expect(source(page)).toContainText('No automatic retry or rollback');
 await expect(source(page).getByRole('button',{name:/retry|approve|cancel/i})).toHaveCount(0);
});

test('unreadable source intent is preserved and cannot create another write',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem(`skyra.code.source-intent.v1.session.${'b'.repeat(32)}`,'{invalid'));
 await open(page,'&verificationComplete=1');await approve(page);
 await expect(source(page)).toContainText('saved source approval is unreadable');
 await source(page).getByRole('button',{name:'Check existing delivery',exact:true}).click();
 await expect(source(page).getByRole('button',{name:'Approve project-file delivery',exact:true})).toHaveCount(0);
 expect(await page.evaluate(()=>localStorage.getItem('fixture.source-confirms'))).toBeNull();
});

test('failed verification exposes bounded reported locations without raw diagnostics',async({page})=>{
 await open(page,'&verificationFailed=1');await approve(page);
 await expect(region(page)).toContainText('Verification: failed');
 await region(page).getByText('Reported test diagnostics',{exact:true}).click();
 await expect(region(page)).toContainText('src/feature.ts:12 · TS2304');
 await expect(region(page)).toContainText('not a confirmed root cause');
 await expect(region(page)).toContainText('Diagnostic coverage is limited');
 await expect(region(page)).not.toContainText('PRIVATE_RAW_OUTPUT');await expect(region(page)).not.toContainText('PRIVATE_ASSERTION');
 await expect(region(page).getByRole('button',{name:/retry|apply/i})).toHaveCount(0);
 await page.screenshot({path:'../../.results/test-diagnostic-feedback-light.png',fullPage:true});
 await page.evaluate(()=>document.documentElement.dataset.theme='dark');
 await page.screenshot({path:'../../.results/test-diagnostic-feedback-dark.png',fullPage:true});
});

test('revised proposal review explains a fresh copy and still requires owner consent',async({page})=>{
 await open(page,'&verificationRevision=1&verificationComplete=1');
 await region(page).getByRole('button',{name:'Review verification',exact:true}).click();
 await expect(region(page)).toContainText('fresh copy of the unchanged project source');
 await expect(region(page)).toContainText('Earlier snapshots and their results will be preserved');
 await expect(region(page).getByRole('button',{name:'Approve and queue verification',exact:true})).toBeDisabled();
 await page.screenshot({path:'../../.results/revision-snapshot-review-light.png',fullPage:true});
 await page.evaluate(()=>document.documentElement.dataset.theme='dark');
 await page.screenshot({path:'../../.results/revision-snapshot-review-dark.png',fullPage:true});
 expect(await page.evaluate(()=>localStorage.getItem('fixture.verification-confirms'))).toBeNull();
 await region(page).getByRole('checkbox',{name:/Allow native verification/}).check();
 await region(page).getByRole('button',{name:'Approve and queue verification',exact:true}).click();
 await expect(region(page)).toContainText('Snapshot verification passed');
 await expect(page.getByRole('dialog')).not.toBeVisible();
});

test('inline snapshot approval reports baseline failure and verified pass without source delivery',async({page})=>{
 await open(page,'&verificationComplete=1');await approve(page);
 await expect(region(page).getByText('Snapshot verification passed',{exact:true})).toBeVisible();
 await expect(region(page)).toContainText('Before change: not passed · exit 1');
 await expect(region(page)).toContainText('After change: passed · exit 0');
 await expect(region(page)).toContainText('Source delivery requires a separate review.');
 await expect(page.getByRole('dialog')).not.toBeVisible();
 expect(await page.evaluate(()=>localStorage.getItem('fixture.verification-confirms'))).toBe('1');
 await page.screenshot({path:'../../.results/snapshot-verification-light.png',fullPage:true});
 await page.evaluate(()=>document.documentElement.dataset.theme='dark');
 await page.screenshot({path:'../../.results/snapshot-verification-dark.png',fullPage:true});
});

test('lost approval response survives reload and reconciles without another confirmation',async({page})=>{
 await open(page,'&verificationLost=1');await approve(page);
 await expect(region(page).getByRole('button',{name:'Check saved approval',exact:true})).toBeVisible();
 const key=`skyra.code.change-intent.v1.session.${proposal}`;
 const pending=await page.evaluate(key=>localStorage.getItem(key),key);expect(pending).not.toBeNull();
 await page.reload();await expand(page);
 expect(await page.evaluate(key=>localStorage.getItem(key),key)).toBe(pending);
 await region(page).getByRole('button',{name:'Check saved approval',exact:true}).click();
 await expect(region(page)).toContainText('Verification: queued');
 expect(await page.evaluate(()=>localStorage.getItem('fixture.verification-confirms'))).toBe('1');
 expect(await page.evaluate(key=>localStorage.getItem(key),key)).toBeNull();
});

test('Ask mode retains explicit step approval before verification can complete',async({page})=>{
 await open(page,'&verificationAsk=1&verificationComplete=1');await approve(page);
 await expect(region(page)).toContainText('Verification: waiting approval');
 await expect(region(page).getByText('Snapshot verification passed',{exact:true})).toHaveCount(0);
 await region(page).getByRole('button',{name:'Approve test step',exact:true}).click();
 await expect(region(page).getByText('Snapshot verification passed',{exact:true})).toBeVisible();
});

test('pause resume and Stop control only the accepted snapshot assignment',async({page})=>{
 await open(page);await approve(page);
 await region(page).getByRole('button',{name:'Pause verification',exact:true}).click();
 await expect(region(page)).toContainText('Verification: paused');
 await region(page).getByRole('button',{name:'Resume verification',exact:true}).click();
 await expect(region(page)).toContainText('Verification: queued');
 await region(page).getByRole('button',{name:'Stop verification',exact:true}).click();
 await expect(region(page)).toContainText('Verification: cancelled');
 expect(await page.evaluate(()=>localStorage.getItem('fixture.verification-confirms'))).toBe('1');
});

test('unreadable pending approval remains blocked rather than starting a replacement',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem('skyra.code.change-intent.v1.session.'+'b'.repeat(32),'not-json'));
 await open(page);
 await expect(region(page).getByRole('button',{name:'Review verification',exact:true})).toBeDisabled();
 await region(page).getByRole('button',{name:'Check existing verification',exact:true}).click();
 await expect(region(page)).toContainText('unreadable approval was preserved');
 await expect(region(page).getByRole('button',{name:'Approve and queue verification',exact:true})).toHaveCount(0);
 expect(await page.evaluate(()=>localStorage.getItem('fixture.verification-confirms'))).toBeNull();
});

test('a later chat response shows actual verification observations as compact scoped evidence',async({page})=>{
 await page.addInitScript(()=>{
  localStorage.removeItem('skyra-code.task-mode.v1');
  localStorage.setItem('fixture.normal-messages',JSON.stringify({session:[
   {id:1,role:'user',content:'Check the approved snapshot verification.'},
   {id:2,role:'tool',content:JSON.stringify({kind:'coding.investigation_result',action:'verification',round:1,turn_id:'e'.repeat(32),result:{
    chat:'session',proposal_id:'a'.repeat(32),request_id:'b'.repeat(32),run_id:'c'.repeat(32),assignment_id:'d'.repeat(32),state:'completed',run_state:'ready_for_review',position:4,maximum_steps:4,integrity_confirmed:true,control:null,approval:null,
    checks:[{phase:'before',passed:false,exit_code:1,cleanup_confirmed:true},{phase:'after',passed:true,exit_code:0,cleanup_confirmed:true}],source_delivery:'not_requested',scope:'registered_snapshot',stdout:'PRIVATE_RAW_OUTPUT'}})},
   {id:3,role:'assistant',content:'The snapshot checks passed. Overall goal acceptance remains separate.'}
  ]}));
 });
 await page.goto('/?preview=1');
 await expect(page.locator('details.activity-group > summary')).toContainText('Snapshot verification passed');
 await page.locator('details.activity-group > summary').click();
 await page.locator('[data-message-id="2"] summary').click();
 const evidence=page.locator('[data-message-id="2"]');
 await expect(evidence).toContainText('Before change: not passed (exit 1)');
 await expect(evidence).toContainText('After change: passed (exit 0)');
 await expect(evidence).not.toContainText('PRIVATE_RAW_OUTPUT');await expect(evidence.locator('pre')).toHaveCount(0);
 await expect(evidence.getByRole('button')).toHaveCount(0);
});
