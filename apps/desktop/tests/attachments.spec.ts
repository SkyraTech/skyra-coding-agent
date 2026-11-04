import {test,expect} from '@playwright/test';
async function open(page:any,suffix=''){
 await page.addInitScript(()=>localStorage.removeItem('skyra-code.task-mode.v1'));
 await page.goto('/?preview=1'+suffix);
 await page.getByRole('button',{name:'Open project folder'}).click();
 await page.getByRole('button',{name:'Browse…',exact:true}).click();
 await page.getByRole('button',{name:'Open project',exact:true}).click();
 await expect(page.getByLabel('Task mode',{exact:true})).toHaveValue('chat');
 await expect(page.getByRole('button',{name:'Attach text, code or document',exact:true})).toBeEnabled();
}
async function paste(page:any,text:string){
 await page.getByLabel('Coding task',{exact:true}).evaluate((el:HTMLTextAreaElement,value:string)=>{
  el.focus();const data=new DataTransfer();data.setData('text/plain',value);
  el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
 },text);
}

test('document selection uses an honest text-extraction notice instead of decoding binary as a text preview',async({page})=>{
 await open(page);
 const input=page.getByLabel('Attach text, code or document file',{exact:true});
 await expect(input).toHaveAttribute('accept',/\.pdf.*\.docx.*\.xlsx.*\.pptx/);
 // Transport fixture tests the UI boundary only; real parser acceptance is native.
 await input.setInputFiles({name:'sample.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-1.7 synthetic browser fixture')});
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 await page.getByRole('button',{name:'sample.pdf',exact:true}).click();
 await expect(page.locator('.attachment-text-preview')).toContainText('does not render document layout');
 await expect(page.locator('.attachment-text-preview')).not.toContainText('%PDF-1.7');
});

test('image preview identifies local OCR without pretending to understand visual content',async({page})=>{
 await open(page);
 const input=page.getByLabel('Attach text, code or document file',{exact:true});
 await expect(input).toHaveAttribute('accept',/\.png.*\.jpg.*\.jpeg/);
 await input.setInputFiles({name:'screenshot.png',mimeType:'image/png',buffer:Buffer.from([137,80,78,71,13,10,26,10])});
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 await page.getByRole('button',{name:'screenshot.png',exact:true}).click();
 await expect(page.locator('.attachment-text-preview')).toContainText('local English OCR');
 await expect(page.locator('.attachment-text-preview')).toContainText('does not interpret the visual content');
});
test('large paste becomes an exact durable text attachment and binds to one sent message',async({page})=>{
 await open(page);
 const text=('requirements \u4e16\u754c\r\n').repeat(3000)+'END_OF_FULL_PASTE';
 await paste(page,text);
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('');
 const captured=await page.evaluate(()=>Object.values(JSON.parse(localStorage.getItem('fixture.attachments')||'{}')) as any[]);
 expect(captured).toHaveLength(1);expect(new TextDecoder().decode(new Uint8Array(captured[0].bytes))).toBe(text);
 await page.reload();await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 await page.getByLabel('Coding task',{exact:true}).fill('Summarize the attached requirements');
 await page.screenshot({path:'test-results/attachment-composer.png'});
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 await expect(page.getByLabel('Message attachments')).toHaveCount(0);
 await page.locator('.activity-group > summary').click();
 await page.getByText('Attached files · 1',{exact:true}).click();
 await expect(page.locator('.inspection-activity').filter({hasText:'Attached files'})).toContainText('pasted-text-');
 const messages=await page.evaluate(()=>JSON.parse(localStorage.getItem('fixture.normal-messages')||'{}')['folder-session']);
 expect(messages.filter((m:any)=>m.role==='user')).toHaveLength(1);
});
test('local file selection and removal preserve the typed instruction',async({page})=>{
 await open(page);
 await page.getByLabel('Attach text, code or document file',{exact:true}).setInputFiles({name:'sample.ts',mimeType:'text/plain',buffer:Buffer.from('export const days = 14;')});
 await expect(page.getByLabel('Message attachments')).toContainText('sample.ts');
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 await page.getByRole('button',{name:'sample.ts',exact:true}).click();
 await expect(page.locator('.attachment-text-preview pre')).toContainText('export const days = 14;');
 await page.getByRole('button',{name:'Close preview',exact:true}).click();
 await page.getByLabel('Coding task',{exact:true}).fill('Keep this draft');
 await page.getByRole('button',{name:'Remove sample.ts',exact:true}).click();
 await expect(page.getByLabel('Message attachments')).toHaveCount(0);
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Keep this draft');
});
test('failed upload survives reload and resumes the original file without duplication',async({page})=>{
 await open(page,'&attachmentOffline=1');const text='continuation\n'.repeat(6000)+'TAIL';
 await paste(page,text);
 await expect(page.getByRole('alert')).toContainText('retained');
 await page.reload();await page.getByRole('button',{name:'Retry upload',exact:true}).click();
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 const values=await page.evaluate(()=>Object.values(JSON.parse(localStorage.getItem('fixture.attachments')||'{}')) as any[]);
 expect(values).toHaveLength(1);expect(new TextDecoder().decode(new Uint8Array(values[0].bytes))).toBe(text);
});
test('oversized paste is rejected explicitly without clearing an existing draft',async({page})=>{
 await open(page);await page.getByLabel('Coding task',{exact:true}).fill('Keep existing draft');
 await paste(page,'x'.repeat(1048577));
 await expect(page.getByRole('alert')).toContainText('1 MiB');
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Keep existing draft');
});

test('an attachment can be submitted without an additional typed instruction',async({page})=>{
 await open(page);
 await page.getByLabel('Attach text, code or document file',{exact:true}).setInputFiles({name:'notes.txt',mimeType:'text/plain',buffer:Buffer.from('requirements')});
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByText('Please inspect the attached files.',{exact:true})).toBeVisible();
 await expect(page.getByText('The package metadata lists TypeScript and Vite.',{exact:false})).toBeVisible();
 await expect(page.getByLabel('Message attachments')).toHaveCount(0);
});

test('dropping several files preserves exact bytes, draft and reload recovery',async({page})=>{
 await open(page);await page.getByLabel('Coding task',{exact:true}).fill('Keep my instruction');
 await page.locator('.composer').evaluate(el=>{
  const data=new DataTransfer();data.items.add(new File(['first\r\n\u4e16\u754c'],'first.txt',{type:'text/plain'}));data.items.add(new File(['second'],'second.ts',{type:'text/plain'}));
  el.dispatchEvent(new DragEvent('drop',{dataTransfer:data,bubbles:true,cancelable:true}));
 });
 await expect(page.getByLabel('Message attachments').locator('li')).toHaveCount(2);
 await expect(page.getByLabel('Message attachments')).not.toContainText('Uploading');
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Keep my instruction');
 const rows=await page.evaluate(()=>Object.values(JSON.parse(localStorage.getItem('fixture.attachments')||'{}')) as any[]);
 expect(rows).toHaveLength(2);expect(new TextDecoder().decode(new Uint8Array(rows[0].bytes))).toBe('first\r\n\u4e16\u754c');
 await page.reload();await expect(page.getByLabel('Message attachments').locator('li')).toHaveCount(2);
});

test('simultaneous file drops cannot enter the same batch while bytes are being read',async({page})=>{
 await open(page);
 await page.locator('.composer').evaluate(el=>{
  const original=File.prototype.arrayBuffer;
  File.prototype.arrayBuffer=async function(){if(this.name==='first.txt')await new Promise(resolve=>setTimeout(resolve,150));return original.call(this);};
  for(const name of ['first.txt','second.txt']){
   const data=new DataTransfer();data.items.add(new File([name],name,{type:'text/plain'}));
   el.dispatchEvent(new DragEvent('drop',{dataTransfer:data,bubbles:true,cancelable:true}));
  }
 });
 await expect(page.getByLabel('Message attachments')).toContainText('first.txt');
 await expect(page.getByLabel('Message attachments')).not.toContainText('second.txt');
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 expect(await page.evaluate(()=>Object.values(JSON.parse(localStorage.getItem('fixture.attachments')||'{}')).length)).toBe(1);
});

test('clipboard image shows a real bounded local preview and revokes it on close',async({page})=>{
 await open(page);await page.getByLabel('Coding task',{exact:true}).fill('Describe this screenshot');
 await page.evaluate(()=>{const original=URL.revokeObjectURL;URL.revokeObjectURL=function(url){sessionStorage.setItem('revoked-preview',url);original.call(URL,url);};});
 await page.getByLabel('Coding task',{exact:true}).evaluate(el=>{
  const binary=atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=');
  const data=new DataTransfer();data.items.add(new File([Uint8Array.from(binary,c=>c.charCodeAt(0))],'clipboard.png',{type:'image/png'}));
  el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
 });
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 await page.getByRole('button',{name:'clipboard.png',exact:true}).click();
 const image=page.getByAltText('Local attachment preview');await expect(image).toBeVisible();
 await expect.poll(()=>image.evaluate((el:HTMLImageElement)=>el.naturalWidth)).toBe(1);
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Describe this screenshot');
 const url=await image.getAttribute('src');expect(url).toMatch(/^blob:/);
 await page.getByRole('button',{name:'Close preview',exact:true}).click();
 await expect(image).toHaveCount(0);await expect.poll(()=>page.evaluate(()=>sessionStorage.getItem('revoked-preview'))).toBe(url);
 await page.screenshot({path:'test-results/clipboard-image-closed.png'});
});

test('file batch limits reject the whole selection before saving any file',async({page})=>{
 await open(page);
 await page.getByLabel('Attach text, code or document file',{exact:true}).setInputFiles(Array.from({length:6},(_,i)=>({name:`file-${i}.txt`,mimeType:'text/plain',buffer:Buffer.from('text')})));
 await expect(page.getByRole('alert')).toContainText('five');await expect(page.getByLabel('Message attachments')).toHaveCount(0);
 expect(await page.evaluate(()=>Object.values(JSON.parse(localStorage.getItem('fixture.attachments')||'{}')).length)).toBe(0);
});

test('interrupted batch reports remaining files honestly and retains the first for retry',async({page})=>{
 await open(page,'&attachmentOffline=1');
 await page.getByLabel('Attach text, code or document file',{exact:true}).setInputFiles([
  {name:'first.txt',mimeType:'text/plain',buffer:Buffer.from('retained')},
  {name:'second.txt',mimeType:'text/plain',buffer:Buffer.from('not yet saved')},
 ]);
 await expect(page.getByRole('alert')).toContainText('Remaining files were not added');
 await expect(page.getByLabel('Message attachments').locator('li')).toHaveCount(1);
 await page.reload();await page.getByRole('button',{name:'Retry upload',exact:true}).click();
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
});

test('saved chat file catalogue filters names and downloads exact originals without a model call',async({page})=>{
 await open(page);
 const original='original \u4e16\u754c\r\n'.repeat(4000);
 await page.getByLabel('Attach text, code or document file',{exact:true}).setInputFiles({name:'requirements.txt',mimeType:'text/plain',buffer:Buffer.from(original)});
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 await page.getByRole('button',{name:'Chat files',exact:true}).click();
 const files=page.getByLabel('Saved chat files');await expect(files).toContainText('requirements.txt');
 await files.getByRole('textbox').fill('missing');await expect(files.getByRole('button',{name:'Download original'})).toHaveCount(0);
 await files.getByRole('textbox').fill('requirements');
 const waiting=page.waitForEvent('download');await files.getByRole('button',{name:'Download original',exact:true}).click();
 const downloaded=await waiting;expect(downloaded.suggestedFilename()).toBe('requirements.txt');
 const {readFile}=await import('node:fs/promises');expect(await readFile((await downloaded.path())!,'utf8')).toBe(original);
 expect(await page.evaluate(()=>Object.keys(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')))).toHaveLength(0);
 await page.screenshot({path:'test-results/saved-chat-files.png'});
});

test('unused file removal is confirmed inline and clears the matching local selection',async({page})=>{
 await open(page);await page.getByLabel('Coding task',{exact:true}).fill('Keep this instruction');
 await page.getByLabel('Attach text, code or document file',{exact:true}).setInputFiles({name:'unused.txt',mimeType:'text/plain',buffer:Buffer.from('unused')});
 await expect(page.getByLabel('Message attachments')).toContainText('Ready');
 await page.getByRole('button',{name:'Chat files',exact:true}).click();const files=page.getByLabel('Saved chat files');
 await files.getByRole('button',{name:'Remove unused file',exact:true}).click();
 await expect(page.getByLabel('Message attachments')).toContainText('unused.txt');
 await files.getByRole('button',{name:'Keep file',exact:true}).click();
 await files.getByRole('button',{name:'Remove unused file',exact:true}).click();
 await files.getByRole('button',{name:'Confirm removal',exact:true}).click();
 await expect(files).not.toContainText('unused.txt');await expect(page.getByLabel('Message attachments')).toHaveCount(0);
 await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('Keep this instruction');
});

test('old upload cleanup requires a visible review and preserves ready files',async({page})=>{
 await open(page);
 await page.getByLabel('Attach text, code or document file',{exact:true}).setInputFiles([{name:'partial.txt',mimeType:'text/plain',buffer:Buffer.from('partial')},{name:'keep.txt',mimeType:'text/plain',buffer:Buffer.from('ready')}]);
 await expect(page.getByLabel('Message attachments')).toContainText('keep.txt');
 await expect(page.getByLabel('Message attachments')).not.toContainText('Uploading');
 await page.evaluate(()=>{const rows=JSON.parse(localStorage.getItem('fixture.attachments')||'{}');for(const row of Object.values(rows) as any[])if(row.original_name==='partial.txt'){row.state='uploading';row.cleanupEligible=true;}localStorage.setItem('fixture.attachments',JSON.stringify(rows));});
 await page.getByRole('button',{name:'Chat files',exact:true}).click();const files=page.getByLabel('Saved chat files');
 await files.getByRole('button',{name:'Review old uploads',exact:true}).click();const review=page.getByLabel('Old upload cleanup review');
 await expect(review).toContainText('partial.txt');await expect(review).not.toContainText('keep.txt');
 await review.getByRole('button',{name:'Keep uploads',exact:true}).click();
 expect(await page.evaluate(()=>Object.values(JSON.parse(localStorage.getItem('fixture.attachments')||'{}')).filter((row:any)=>row.state==='removed').length)).toBe(0);
 await files.getByRole('button',{name:'Review old uploads',exact:true}).click();await page.getByRole('button',{name:'Confirm cleanup of 1 upload',exact:true}).click();
 await expect(files.getByRole('status')).toContainText('1 old upload cleaned');await expect(files).toContainText('keep.txt');
 await expect(page.getByLabel('Message attachments')).not.toContainText('partial.txt');
 expect(await page.evaluate(()=>Object.keys(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')).length)).toBe(0);
});
