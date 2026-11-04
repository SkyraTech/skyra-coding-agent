import {test,expect} from '@playwright/test';
import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
const job='a'.repeat(32),text='# Synthetic document output\n';
async function seed(page:any,state='completed',preview=false,failure:string|null=null,reused=false){
 const bytes=preview?await readFile(new URL('../src-tauri/icons/icon.png',import.meta.url)):Buffer.from(text),name=preview?'preview-001.png':'content.md',status={job_id:job,operation:failure?'convert':'create',state,execution:['completed','failed'].includes(state)?'finished':'running',has_artifacts:state==='completed',failure};
 const row={chat:'session',status,files:[{name,size_bytes:bytes.length,sha256:createHash('sha256').update(bytes).digest('hex'),media_type:preview?'image/png':'text/markdown',content_class:preview?'original-content-output':'reference'}],content:{[name]:bytes.toString('base64')}};
 await page.addInitScript(({job,row,status,reused}:any)=>{
  localStorage.setItem('fixture.documents',JSON.stringify({[job]:row}));
  const messages=[{id:1,role:'user',content:'Create a document.'},{id:2,role:'tool',content:JSON.stringify({kind:'coding.document_status',...status})}];
  if(reused)messages.push({id:3,role:'tool',content:JSON.stringify({kind:'coding.investigation_result',action:'document',round:2,result:{...status,reused_existing_job:true}})});
  localStorage.setItem('fixture.normal-messages',JSON.stringify({session:messages}));
 },{job,row,status,reused});
}
test('owned document output downloads exact bytes without exposing technical hashes',async({page})=>{
 await seed(page);await page.goto('/?preview=1');const output=page.getByRole('region',{name:'Document output'});
 await expect(output).toContainText('content.md');await expect(output).not.toContainText('sha256');
 const download=page.waitForEvent('download');await output.getByRole('button',{name:'Save content.md'}).click();
 const saved=await download;expect(saved.suggestedFilename()).toBe('content.md');expect(await readFile((await saved.path())!,'utf8')).toBe(text);
 await page.screenshot({path:'../../.results/document-outputs.png',fullPage:true});
});
test('Stop targets the selected document and does not claim the worker was killed',async({page})=>{
 await seed(page,'running');await page.goto('/?preview=1');const output=page.getByRole('region',{name:'Document output'});
 await output.getByRole('button',{name:'Stop document'}).click();await expect(output).toContainText('Late worker output will be withheld');await expect(output.getByRole('button',{name:/Save/})).toHaveCount(0);
});
test('rendered PNG evidence opens inline and closes without a popup or download',async({page})=>{
 await seed(page,'completed',true);await page.goto('/?preview=1');const output=page.getByRole('region',{name:'Document output'});
 await output.getByRole('button',{name:'View preview-001.png'}).click();const image=page.getByRole('img',{name:'Rendered document page preview-001.png'});
 await expect(image).toBeVisible();expect(await image.evaluate((node:HTMLImageElement)=>node.naturalWidth)).toBeGreaterThan(0);
 await output.getByRole('button',{name:'Close preview'}).click();await expect(image).toHaveCount(0);
});

test('renderer timeout is explained in chat and output without technical error text',async({page})=>{
 await seed(page,'failed',false,'renderer_conversion_timeout');await page.goto('/?preview=1');
 const output=page.getByRole('region',{name:'Document output'});
 await expect(output).toContainText('Document conversion exceeded its time limit.');
 await expect(output.getByRole('button',{name:/Save/})).toHaveCount(0);
 await expect(output.getByText('Document conversion exceeded its time limit.',{exact:false})).toBeVisible();
 await page.locator('details.activity-group > summary').click();
 const history=page.locator('[data-message-id="2"]');await history.locator('summary').click();
 await expect(history.getByText('Document conversion exceeded its time limit.',{exact:false})).toBeVisible();
 await expect(page.locator('body')).not.toContainText('renderer_conversion_timeout');
 await page.screenshot({path:'../../.results/document-renderer-failure.png',fullPage:true});
});

test('reused failed job has one output section and does not show save or success',async({page})=>{
 await seed(page,'failed',false,'execution_failed',true);await page.goto('/?preview=1');
 await expect(page.getByRole('region',{name:'Document output'})).toHaveCount(1);
 await expect(page.getByRole('button',{name:/Save /})).toHaveCount(0);
 await expect(page.locator('details.activity-group > summary')).toContainText('Existing document job reused');
 await page.locator('details.activity-group > summary').click();
 const reused=page.locator('[data-message-id="3"]');await reused.locator('summary').click();
 await expect(reused).toContainText('No new job was started.');
 await expect(reused).toContainText('Document processing failed.');
 await page.screenshot({path:'../../.results/document-reuse-history.png',fullPage:true});
});

test('unconfirmed admission explains that no replacement was started without output controls',async({page})=>{
 await page.addInitScript(()=>localStorage.setItem('fixture.normal-messages',JSON.stringify({session:[
  {id:1,role:'user',content:'Check my document request.'},
  {id:2,role:'tool',content:JSON.stringify({kind:'coding.investigation_result',action:'document',round:2,
   result:{error_code:'document_admission_unconfirmed',error:'No job restarted.'}})}
 ]})));
 await page.goto('/?preview=1');
 await expect(page.locator('details.activity-group > summary')).toContainText('Document admission is unconfirmed');
 await page.locator('details.activity-group > summary').click();
 const activity=page.locator('[data-message-id="2"]');await activity.locator('summary').click();
 await expect(activity).toContainText('No replacement job was started.');
 await expect(page.getByRole('region',{name:'Document output'})).toHaveCount(0);
 await expect(page.getByRole('dialog')).not.toBeVisible();
});
