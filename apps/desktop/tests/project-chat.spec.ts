import {test,expect} from '@playwright/test';

test('automated goal instructions are labelled separately and private goal metadata stays hidden',async({page})=>{
 await page.addInitScript(()=>{
  localStorage.removeItem('skyra-code.task-mode.v1');
  localStorage.setItem('fixture.normal-messages',JSON.stringify({session:[
   {id:1,role:'user',content:'Inspect the synthetic project.'},
   {id:2,role:'user',content:'Investigate the approved goal step.'},
   {id:3,role:'tool',content:JSON.stringify({kind:'coding.goal_turn_started',run_id:'a'.repeat(32),turn_id:'b'.repeat(32),round:1,message_id:2,project:'project',chat:'session',private:'PRIVATE_GOAL_METADATA'})},
   {id:4,role:'assistant',content:'The source was inspected. Acceptance remains unverified.'}
  ]}));
 });
 await page.goto('/?preview=1');
 await expect(page.locator('[data-message-id="1"] .message-label')).toContainText('You');
 await expect(page.locator('[data-message-id="2"] .message-label')).toHaveText('SGoal instruction');
 await expect(page.locator('[data-message-id="2"]')).toHaveClass(/assistant/);
 await page.locator('details.activity-group > summary').click();
 await expect(page.locator('[data-message-id="3"]')).toContainText('Goal instruction recorded');
 await expect(page.locator('body')).not.toContainText('PRIVATE_GOAL_METADATA');
 await page.screenshot({path:'../../.results/chat-goal-instruction.png',fullPage:true});
});

test('read-only file proposal shows before and replacement without apply controls',async({page})=>{
 await page.addInitScript(()=>{
  localStorage.removeItem('skyra-code.task-mode.v1');
  localStorage.setItem('fixture.normal-messages',JSON.stringify({session:[
   {id:1,role:'user',content:'Propose a change to the synthetic count.'},
   {id:2,role:'tool',content:JSON.stringify({kind:'coding.investigation_result',action:'change',turn_id:'a'.repeat(32),round:2,
    result:{turn_id:'a'.repeat(32),proposal_id:'b'.repeat(32),path:'src/feature.ts',state:'proposed',applied:false,tests_run:false,
     source_sha256:'c'.repeat(64),proposed_sha256:'d'.repeat(64),before:'export const count = 1;',after:'export const count = 2;'}})},
   {id:3,role:'assistant',content:'This is a proposed replacement. The project has not been changed or tested.'}
  ]}));
 });
 await page.goto('/?preview=1');
 await expect(page.locator('details.activity-group > summary')).toContainText('File change proposed');
 await page.locator('details.activity-group > summary').click();
 await page.locator('[data-message-id="2"] summary').click();
 const entry=page.locator('[data-message-id="2"]');
 await expect(entry).toContainText('Recorded as an unapplied, untested proposal.');
 await expect(entry.locator('pre').nth(0)).toHaveText('export const count = 1;');
 await expect(entry.locator('pre').nth(1)).toHaveText('export const count = 2;');
 await expect(entry).not.toContainText('source_sha256');
 await expect(entry.getByRole('button',{name:'Review verification',exact:true})).toHaveCount(1);
 await expect(entry.getByRole('button',{name:'Approve and queue verification',exact:true})).toHaveCount(0);
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await page.screenshot({path:'../../.results/chat-code-proposal.png',fullPage:true});
});

test('recalled goal shows its earlier proposal without approval or raw request data',async({page})=>{
 await page.addInitScript(()=>{
  localStorage.removeItem('skyra-code.task-mode.v1');
  localStorage.setItem('fixture.normal-messages',JSON.stringify({session:[
   {id:3,role:'user',content:'Continue the earlier plan.'},
   {id:4,role:'tool',content:JSON.stringify({kind:'coding.investigation_result',action:'goal',turn_id:'b'.repeat(32),round:1,
    result:{goal_id:'a'.repeat(32),user_message_id:1,source_message_id:2,source_sha256:'c'.repeat(64),revision:1,state:'proposed',acceptance_state:'unverified',starts_work:false,
     objective:'Continue the synthetic feature',steps:[{id:'1',description:'Inspect the existing conventions',state:'proposed'}],
     acceptance:[{id:'1',description:'Verify the agreed behaviour',state:'unverified'}],assumptions:[],questions:[],original_request_excerpt:'PRIVATE_REQUEST_METADATA'}})},
   {id:5,role:'assistant',content:'The earlier proposal is recalled. Its checks remain unverified.'}
  ]}));
 });
 await page.goto('/?preview=1');
 await expect(page.locator('details.activity-group > summary')).toContainText('Earlier plan recalled');
 await page.locator('details.activity-group > summary').click();
 await page.locator('[data-message-id="4"] summary').click();
 await expect(page.locator('[data-message-id="4"]')).toContainText('Inspect the existing conventions');
 await expect(page.locator('[data-message-id="4"]')).toContainText('acceptance is unverified');
 await expect(page.locator('[data-message-id="4"]')).not.toContainText('PRIVATE_REQUEST_METADATA');
 await expect(page.locator('[data-message-id="4"] pre')).toHaveCount(0);
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await page.screenshot({path:'../../.results/recalled-goal-plan.png',fullPage:true});
});

test('proposed plan is readable in normal chat and does not imply execution',async({page})=>{
 await page.addInitScript(()=>{
  localStorage.removeItem('skyra-code.task-mode.v1');
  localStorage.setItem('fixture.normal-messages',JSON.stringify({session:[
   {id:1,role:'user',content:'Plan a synthetic feature.'},
   {id:2,role:'tool',content:JSON.stringify({kind:'coding.investigation_result',action:'plan',turn_id:'a'.repeat(32),round:1,
    result:{goal_id:'a'.repeat(32),user_message_id:1,revision:1,state:'proposed',acceptance_state:'unverified',starts_work:false,
     objective:'Inspect and plan a synthetic feature',steps:[{id:'1',description:'Inspect the manifest',state:'proposed'}],
     acceptance:[{id:'1',description:'Cite the inspected source',state:'unverified'}],assumptions:[],questions:[]}})},
   {id:3,role:'assistant',content:'I propose inspecting the manifest first. Acceptance remains unverified.'}
  ]}));
 });
 await page.goto('/?preview=1');
 await expect(page.locator('details.activity-group > summary')).toContainText('Plan proposed');
 await page.locator('details.activity-group > summary').click();
 await page.locator('[data-message-id="2"] summary').click();
 await expect(page.locator('[data-message-id="2"]')).toContainText('acceptance is unverified');
 await expect(page.locator('[data-message-id="2"]')).toContainText('Inspect the manifest');
 await expect(page.locator('[data-message-id="2"]')).toContainText('Cite the inspected source');
 await expect(page.locator('[data-message-id="2"] pre')).toHaveCount(0);
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await expect(page.getByText('I propose inspecting the manifest first. Acceptance remains unverified.',{exact:true})).toBeVisible();
 await page.screenshot({path:'../../.results/proposed-goal-plan.png',fullPage:true});
});

test('rejected response correction appears in history without claiming task completion',async({page})=>{
 await page.addInitScript(()=>{
  localStorage.removeItem('skyra-code.task-mode.v1');
  const event={kind:'coding.investigation_protocol',turn_id:'a'.repeat(32),round:2,
   remaining_calls:2,phase:'stopped',reason:'correction_exhausted'};
  localStorage.setItem('fixture.normal-messages',JSON.stringify({session:[
   {id:1,role:'user',content:'Inspect the synthetic project.'},
   {id:2,role:'tool',content:JSON.stringify(event)},
   {id:3,role:'assistant',content:'The requested result is not verified. Rejected requests were not executed.'}
  ]}));
 });
 await page.goto('/?preview=1');
 await expect(page.getByText('The requested result is not verified. Rejected requests were not executed.',{exact:true})).toBeVisible();
 await expect(page.locator('details.activity-group > summary')).toContainText('Response correction stopped');
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('');
 await expect(page.locator('body')).not.toContainText('correction_exhausted');
 await page.screenshot({path:'../../.results/protocol-correction-history.png',fullPage:true});
});

async function openProject(page:any,suffix=''){
 await page.addInitScript(()=>localStorage.removeItem('skyra-code.task-mode.v1'));
 await page.goto('/?preview=1'+suffix);
 await page.getByRole('button',{name:'Open project folder'}).click();
 await page.getByRole('button',{name:'Browse…',exact:true}).click();
 await page.getByRole('button',{name:'Open project',exact:true}).click();
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await expect(page.getByLabel('Task mode',{exact:true})).toHaveValue('chat');
}
test('ordinary project question needs no runner connection and survives reload',async({page})=>{
 await openProject(page);
 await page.getByLabel('Coding task',{exact:true}).fill('What stack does this project use?');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 await expect(page.getByRole('dialog')).not.toBeVisible();
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('');
 await page.reload();
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 await page.screenshot({path:'test-results/normal-project-chat.png'});
});
test('uncertain chat response automatically reconciles the saved turn without duplicate messages',async({page})=>{
 await openProject(page,'&chatResponseLost=1');
 await page.getByLabel('Coding task',{exact:true}).fill('Explain this project');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('');
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 const saved=await page.evaluate(()=>({turns:JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}'),messages:JSON.parse(localStorage.getItem('fixture.normal-messages')||'{}')}));
 expect(Object.keys(saved.turns)).toHaveLength(1);
 expect(saved.messages['folder-session'].filter((m:any)=>m.role==='user')).toHaveLength(1);
 expect(saved.messages['folder-session'].filter((m:any)=>m.role==='assistant')).toHaveLength(1);
});
test('compact composer shows only genuine controls and fits both themes',async({page})=>{
 await page.setViewportSize({width:820,height:650});await openProject(page);
 for(const theme of ['light','dark']){
  await page.evaluate(value=>document.documentElement.dataset.theme=value,theme);
  await expect(page.getByLabel('Task mode',{exact:true})).toBeInViewport();
  await expect(page.getByRole('button',{name:'Send message',exact:true})).toBeInViewport();
  const boxes=await page.locator('.composer-toolbar').evaluate(el=>Array.from(el.children).map(node=>node.getBoundingClientRect().top));
  expect(Math.max(...boxes)-Math.min(...boxes)).toBeLessThan(15);
  await expect(page.getByText('Approved access details',{exact:true})).not.toBeVisible();
  await page.screenshot({path:`test-results/composer-${theme}.png`});
 }
});

test('reload reconciles a completed uncertain response without another send',async({page})=>{
 await openProject(page,'&chatResponseLost=1&chatRecoveryOffline=1');
 await page.getByLabel('Coding task',{exact:true}).fill('Explain the project stack');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByRole('alert')).toBeVisible();
 await page.reload();
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('');
 const turns=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}'));
 expect(Object.keys(turns)).toHaveLength(1);
});

test('accepted message clears immediately and live progress stays in history while next draft survives',async({page})=>{
 await openProject(page,'&chatSlow=1');
 const composer=page.locator('.composer'),input=page.getByLabel('Coding task',{exact:true});
 await input.fill('Please inspect this project');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(input).toHaveValue('');
 await expect(page.locator('.chat-live-activity')).toContainText('Preparing response');
 await expect(composer.locator('[role=status],.composer-status,.chat-live-activity')).toHaveCount(0);
 await expect(composer.locator('.submit-message')).toBeDisabled();
 await input.fill('A separate follow-up draft');
 await expect(composer.locator('.submit-message')).toBeDisabled();
 await page.screenshot({path:'test-results/chat-progress-in-history.png'});
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 await expect(page.locator('.chat-live-activity')).toHaveCount(0);
 await expect(input).toHaveValue('A separate follow-up draft');
 await expect(page.getByRole('button',{name:'Send message',exact:true})).toBeEnabled();
 const saved=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.normal-messages')||'{}'));
 expect(saved['folder-session'].filter((m:any)=>m.role==='user')).toHaveLength(1);
});

test('reloaded generating chat keeps Send disabled until a terminal status is observed',async({page})=>{
 await openProject(page,'&chatSlow=1');
 const input=page.getByLabel('Coding task',{exact:true});
 await input.fill('Inspect the selected folder');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.locator('.chat-live-activity')).toContainText('Preparing response');
 await page.reload();
 await expect(page.locator('.chat-live-activity')).toContainText('Preparing response');
 await input.fill('Keep this follow-up draft');
 await expect(page.locator('.composer .submit-message')).toBeDisabled();
 await page.evaluate(()=>{
   const turns=JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}');
   for(const turn of Object.values(turns) as any[])turn.state='interrupted';
   localStorage.setItem('fixture.normal-turns',JSON.stringify(turns));
 });
 await expect(page.locator('.chat-live-activity')).toHaveCount(0);
 await expect(input).toHaveValue('Keep this follow-up draft');
 await expect(page.getByRole('button',{name:'Send message',exact:true})).toBeEnabled();
});

test('actual tool activity is refreshed inside history before the answer completes',async({page})=>{
 await openProject(page,'&chatInvestigation=1');
 await page.getByLabel('Coding task',{exact:true}).fill('Explain the retention implementation');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.locator('.activity-group > summary')).toContainText('Read file');
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).not.toBeVisible();
 await page.locator('.activity-group > summary').click();
 await page.getByText('Read file · src/main.ts',{exact:true}).click();
 await expect(page.getByText('export const days = 14;',{exact:true})).toBeVisible();
 await expect(page.locator('.composer .submit-message')).toBeDisabled();
 await page.screenshot({path:'test-results/investigation-live-tools.png'});
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
});


test('document search presents readable cited matches and partial coverage without raw JSON',async({page})=>{
 await openProject(page,'&chatInvestigation=1&chatDocumentSearch=1');
 await page.getByLabel('Coding task',{exact:true}).fill('Find invoice 142');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.locator('.activity-group > summary')).toContainText('Searched attachment');
 await page.locator('.activity-group > summary').click();
 await page.getByText('Searched attachment · invoice.pdf',{exact:true}).click();
 const evidence=page.locator('.inspection-activity pre').filter({hasText:'matching extracted region'});
 await expect(evidence).toContainText('page 1, OCR line 1');
 await expect(evidence).toContainText('Invoice <script>inert</script> 142');
 await expect(evidence).toContainText('does not establish absence');
 await expect(evidence).not.toContainText('"matches":');
 await expect(evidence.locator('script')).toHaveCount(0);
});

test('slow admission shows the saved user message in history and preserves a newer draft',async({page})=>{
 await openProject(page,'&chatAdmissionSlow=1');
 const input=page.getByLabel('Coding task',{exact:true});await input.fill('Inspect while admission is slow');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByLabel('Pending user message')).toContainText('Inspect while admission is slow');
 await expect(input).toHaveValue('');
 await expect(page.locator('.composer .pending-user-message')).toHaveCount(0);
 await input.fill('New draft during slow admission');
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 await expect(page.getByLabel('Pending user message')).toHaveCount(0);
 await expect(input).toHaveValue('New draft during slow admission');
 const rows=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.normal-messages')||'{}')['folder-session']);
 expect(rows.filter((row:any)=>row.role==='user'&&row.content==='Inspect while admission is slow')).toHaveLength(1);
});

test('unaccepted saved message survives reload and retries without overwriting a newer draft',async({page})=>{
 await openProject(page,'&chatAdmissionLost=1');
 const input=page.getByLabel('Coding task',{exact:true});await input.fill('Saved original request');
 await page.getByRole('button',{name:'Send message',exact:true}).click();await expect(input).toHaveValue('');
 await page.reload();await expect(page.getByLabel('Pending user message')).toContainText('Saved original request');
 await expect(page.getByRole('button',{name:'Retry saved message',exact:true})).toBeEnabled({timeout:15000});
 await input.fill('New draft must survive');await page.getByRole('button',{name:'Retry saved message',exact:true}).click();
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 await expect(input).toHaveValue('New draft must survive');await expect(page.getByLabel('Pending user message')).toHaveCount(0);
 const rows=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.normal-messages')||'{}')['folder-session']);
 expect(rows.filter((row:any)=>row.role==='user'&&row.content==='Saved original request')).toHaveLength(1);
});

test('corrupt submission journal is preserved and never dispatched during recovery',async({page})=>{
 await openProject(page);
 const key=await page.evaluate(()=>{const s=JSON.parse(localStorage.getItem('skyra-code.selection.v1')||'{}');const key=`skyra.code.chat-turn.v1.${s.project}.${s.session}`;localStorage.setItem(key,'{broken');return key;});
 await page.reload();await expect(page.getByRole('alert')).toContainText('saved message is invalid');
 expect(await page.evaluate(key=>localStorage.getItem(key),key)).toBe('{broken');
 expect(await page.evaluate(()=>Object.keys(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')))).toHaveLength(0);
});

test('two chats continue independently and Stop discards only the selected late reply',async({page})=>{
 await openProject(page,'&chatHold=1');
 const input=page.getByLabel('Coding task',{exact:true});await input.fill('Parallel request A');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByRole('button',{name:'Stop response',exact:true})).toBeEnabled();
 const first=await page.evaluate(()=>JSON.parse(localStorage.getItem('skyra-code.selection.v1')||'{}').session);
 await page.getByRole('button',{name:'＋ New chat',exact:true}).click();
 await expect.poll(()=>page.evaluate(()=>JSON.parse(localStorage.getItem('skyra-code.selection.v1')||'{}').session)).not.toBe(first);
 await expect(page.getByRole('button',{name:'Attach text, code or document',exact:true})).toHaveCount(1);
 await expect(page.getByRole('button',{name:'Attach text, code or document',exact:true})).toBeEnabled();
 await input.fill('Parallel request B');await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByRole('button',{name:'Stop response',exact:true})).toBeEnabled();
 await expect.poll(()=>page.evaluate(()=>Object.values(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')).filter((row:any)=>row.state==='generating').length)).toBe(2);
 await page.getByRole('navigation',{name:'Sessions',exact:true}).getByRole('button',{name:/^Parallel request A/}).click();
 await page.getByRole('button',{name:'Stop response',exact:true}).click();
 await expect(page.locator('.chat-live-activity')).toHaveCount(0);
 await page.evaluate(()=>{const turns=JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}');for(const turn of Object.values(turns) as any[])localStorage.setItem('fixture.release.'+turn.id,'1');});
 await expect.poll(()=>page.evaluate(()=>Object.values(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')).filter((row:any)=>row.state==='completed').length)).toBe(1);
 const saved=await page.evaluate(()=>({turns:Object.values(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')),messages:JSON.parse(localStorage.getItem('fixture.normal-messages')||'{}')}));
 expect(saved.turns.filter((row:any)=>row.state==='interrupted')).toHaveLength(1);
 expect(saved.messages[first].filter((row:any)=>row.role==='assistant')).toHaveLength(0);
 await page.getByRole('navigation',{name:'Sessions',exact:true}).getByRole('button',{name:/^Parallel request B/}).click();
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 await expect(page.locator('.chat-live-activity')).toHaveCount(0);
});
test('Stop explains unconfirmed document cancellation without claiming all work stopped',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem('fixture.document-cancellation',JSON.stringify({cancelled:0,unavailable:1})));
 await openProject(page,'&chatHold=1');
 await page.getByLabel('Coding task',{exact:true}).fill('Create a document and inspect its output.');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await page.getByRole('button',{name:'Stop response',exact:true}).click();
 await expect(page.getByText(/Some document cancellations could not be confirmed/)).toBeVisible();
 await expect(page.getByRole('button',{name:'Send message',exact:true})).toBeVisible();
});

test('an offscreen failure retains its explanation until that chat is opened',async({page})=>{
 await openProject(page,'&chatHold=1');
 await page.getByLabel('Coding task',{exact:true}).fill('Background failure request');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByRole('button',{name:'Stop response',exact:true})).toBeEnabled();
 const first=await page.evaluate(()=>JSON.parse(localStorage.getItem('skyra-code.selection.v1')||'{}'));
 await page.getByRole('button',{name:'＋ New chat',exact:true}).click();
 await expect.poll(()=>page.evaluate(()=>JSON.parse(localStorage.getItem('skyra-code.selection.v1')||'{}').session)).not.toBe(first.session);
 await page.evaluate(()=>{const turns=JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}');for(const row of Object.values(turns) as any[]){row.state='failed';row.failure='provider_http_429';localStorage.setItem('fixture.release.'+row.id,'1');}localStorage.setItem('fixture.normal-turns',JSON.stringify(turns));});
 await page.waitForTimeout(2300); // Let the offscreen observer consume the terminal status.
 expect(await page.evaluate(scope=>localStorage.getItem(`skyra.code.chat-turn.v1.${scope.project}.${scope.session}`),first)).not.toBeNull();
 await page.getByRole('navigation',{name:'Sessions',exact:true}).getByRole('button',{name:/^Background failure request/}).click();
 await expect(page.getByLabel('Response failed',{exact:true})).toContainText('rate or quota limit');
 await expect(page.locator('.chat-live-activity')).toHaveCount(0);
 const before=await page.evaluate(()=>localStorage.getItem('fixture.normal-messages'));
 await page.reload();await expect(page.getByLabel('Response failed',{exact:true})).toContainText('rate or quota limit');
 expect(await page.evaluate(()=>localStorage.getItem('fixture.normal-messages'))).toBe(before);
 expect(await page.evaluate(()=>Object.keys(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')).length)).toBe(1);
});

test('device network status is distinct from local host health and never dispatches a message',async({page})=>{
 await openProject(page);const status=page.getByLabel('Connection status',{exact:true});
 await expect(status).toContainText('Local service available');
 await page.getByLabel('Coding task',{exact:true}).fill('Keep my offline draft');
 await page.context().setOffline(true);await expect(status).toContainText('device network offline');
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Keep my offline draft');
 expect(await page.evaluate(()=>Object.keys(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')))).toHaveLength(0);
 await page.context().setOffline(false);await expect(status).not.toContainText('device network offline');
});

test('a previous host response remains recoverable without the local request journal',async({page})=>{
 await openProject(page,'&chatHold=1');
 await page.getByLabel('Coding task',{exact:true}).fill('Request before host restart');await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByRole('button',{name:'Stop response',exact:true})).toBeEnabled();
 await page.evaluate(()=>{for(const key of Object.keys(localStorage))if(key.startsWith('skyra.code.chat-turn.v1.'))localStorage.removeItem(key);const turns=JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}');for(const row of Object.values(turns) as any[])row.unobserved=true;localStorage.setItem('fixture.normal-turns',JSON.stringify(turns));});
 const before=await page.evaluate(()=>localStorage.getItem('fixture.normal-messages'));await page.reload();
 await expect(page.getByLabel('Response needs attention',{exact:true})).toContainText('will not send the request again');
 await page.getByRole('button',{name:'Stop this response',exact:true}).click();
 await expect(page.getByLabel('Response stopped',{exact:true})).toBeVisible();
 expect(await page.evaluate(()=>localStorage.getItem('fixture.normal-messages'))).toBe(before);
 expect(await page.evaluate(()=>Object.values(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')).map((row:any)=>row.state))).toEqual(['interrupted']);
 await page.reload();await expect(page.getByLabel('Response stopped',{exact:true})).toBeVisible();
});
