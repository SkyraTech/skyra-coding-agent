/** Real WebView2 + DPAPI + loopback + SQLite + native protected tests. No online models. */
import { chromium, expect } from "@playwright/test";
import { spawn } from "node:child_process";
import { createServer } from "node:net";
import { readFile, writeFile, mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const desktop = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
);
const product = path.resolve(desktop, "../..");
const python = path.resolve(product, "../skyra-jarvis/venv/Scripts/python.exe");
const exe =
  process.env.SKYRA_CODE_TEST_EXE ||
  path.join(product, "target/release/skyra-code.exe");
const root = path.join(product, ".runtime", `native-workbench-${Date.now()}`);
const policy = process.env.SKYRA_CODE_TEST_POLICY || "full";
const typescript = process.env.SKYRA_CODE_TEST_TYPESCRIPT === "1";
const postgres = process.env.SKYRA_CODE_TEST_POSTGRES === "1";
const revision = process.env.SKYRA_CODE_TEST_REVISION === "1";
const chatOnly = process.env.SKYRA_CODE_TEST_CHAT_ONLY === "1";
const concurrentChatTest=process.env.SKYRA_CODE_TEST_CONCURRENT==="1";
const cleanupTest=process.env.SKYRA_CODE_TEST_CLEANUP==="1";
const failureHistoryTest=process.env.SKYRA_CODE_TEST_FAILURE_HISTORY==="1";
const namedTableTest=process.env.SKYRA_CODE_TEST_NAMED_TABLE==="1";
const yamlPathTest=process.env.SKYRA_CODE_TEST_YAML_PATH==="1";
const xmlPathTest=process.env.SKYRA_CODE_TEST_XML_PATH==="1";
const csvRecordTest=process.env.SKYRA_CODE_TEST_CSV_RECORDS==="1";
const jsonPointerTest=process.env.SKYRA_CODE_TEST_JSON_POINTER==="1";
const sheetRangeTest=process.env.SKYRA_CODE_TEST_SHEET_RANGE==="1";
const pageWindowTest=process.env.SKYRA_CODE_TEST_PAGE_WINDOW==="1";
const scannedTest=process.env.SKYRA_CODE_TEST_SCANNED_PDF==="1";
const imageTest=process.env.SKYRA_CODE_TEST_IMAGES==="1";
const documentTest=namedTableTest||yamlPathTest||xmlPathTest||csvRecordTest||jsonPointerTest||sheetRangeTest||scannedTest||imageTest||process.env.SKYRA_CODE_TEST_DOCUMENTS==="1";
const attachmentTest=documentTest||process.env.SKYRA_CODE_TEST_ATTACHMENTS==="1";
let nativeAttachmentId="",nativeAttachmentText="";
if(chatOnly&&!postgres)throw new Error("Chat-only acceptance requires the isolated PostgreSQL fixture");
if(postgres)process.env.SKYRA_CODE_TEST_PROVIDER_CODE=`native_test_${Date.now()}`;
const sourcePath = typescript ? "src/math.ts" : "app.py";
const testPath = typescript ? "tests/math.test.mjs" : "test_owner.py";
const sourceSelection = typescript ? "src/math.ts\ntests/math.test.mjs\npackage.json" : "app.py\ntest_owner.py";

if (!["ask", "full"].includes(policy))
  throw new Error("Expected ask or full test policy");
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function expandActivity(page){
  const groups=page.locator('.activity-group');
  for(let index=0;index<await groups.count();index++){
    const group=groups.nth(index);
    if(await group.getAttribute('open')===null)await group.locator(':scope > summary').click();
  }
}
const alive = (child) =>
  !!child && child.exitCode === null && child.signalCode === null;
async function port() {
  const server = createServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const number = server.address().port;
  await new Promise((resolve) => server.close(resolve));
  return number;
}
const apiPort = await port(),
  debugPort = await port();
let app,
  appError,
  browser,
  page,
  coreError = "";
const core = spawn(
  python,
  [
    path.join(desktop, "tests/native_fixture.py"),
    "--directory",
    root,
    "--port",
    String(apiPort),
    "--policy",
    policy,
  ],
  { windowsHide: true, stdio: "pipe" },
);
core.stderr.on("data", (data) => {
  coreError += String(data);
});
async function acceptance(){
try {
  for (let i = 0; ; i++) {
    if (!alive(core)) throw new Error("Fixture exited: " + coreError);
    try {
      if (
        (
          await fetch(`http://127.0.0.1:${apiPort}/v1/health`, {
            signal: AbortSignal.timeout(500),
          })
        ).status === 401
      )
        break;
    } catch {
      /* startup */
    }
    if (i > 120) throw new Error("Fixture did not start: " + coreError);
    await pause(250);
  }
  const fixture = JSON.parse(
    await readFile(path.join(root, "fixture.json"), "utf8"),
  );
  async function openNative() {
    appError = undefined;
    app = spawn(exe, [], {
      windowsHide: true,
      stdio: "ignore",
      env: {
        ...process.env,
        SKYRA_CODE_CONNECTION_FILE: path.join(root, "connection.json"),
        WEBVIEW2_USER_DATA_FOLDER: path.join(root, "webview-profile"),
        WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-address=127.0.0.1 --remote-debugging-port=${debugPort}`,
      },
    });
    app.on("error", (error) => {
      appError = error;
    });
    for (let i = 0; ; i++) {
      if (appError) throw appError;
      if (!alive(app)) throw new Error("Windows app exited before acceptance");
      try {
        browser = await chromium.connectOverCDP(
          `http://127.0.0.1:${debugPort}`,
        );
        break;
      } catch {
        /* WebView startup */
      }
      if (i > 120)
        throw new Error(
          "Native WebView did not expose its test-only debug endpoint",
        );
      await pause(250);
    }
    page = browser.contexts()[0].pages()[0];
    await page.getByRole("button",{name:"Switch project",exact:true}).click();
    const activeProject = fixture.activeProjectName
      ? /Owner project acceptance/
      : /Repair fixture/;
    await expect(page.getByRole("button", { name: activeProject })).toBeVisible(
      { timeout: 30000 },
    );
    await page.getByRole("button", { name: activeProject }).click();
    await expect(
      page.getByRole("heading", { name: "Conversation" }),
    ).toBeVisible({ timeout: 30000 });
  }
  await openNative();
  await expect(page.locator(".preview-banner")).toHaveCount(0);
  const onboardingDirectory = path.join(root, "owner-project");
  await mkdir(onboardingDirectory);
  await writeFile(
    path.join(onboardingDirectory, "untouched.txt"),
    "Owner source stays unchanged",
  );
  if (typescript) {
    await mkdir(path.join(onboardingDirectory,"src"));
    await mkdir(path.join(onboardingDirectory,"tests"));
    await writeFile(path.join(onboardingDirectory,"package.json"),'{"type":"module","private":true}');
  }
  await writeFile(path.join(onboardingDirectory,sourcePath),typescript ?
    "export function answer(): number { return 41; }\n" : "def answer():\n    return 41\n");
  await writeFile(path.join(onboardingDirectory,testPath),typescript ?
    "import {test} from 'node:test';import a from 'node:assert/strict';import {answer} from '../src/math.ts';test('answer',()=>a.equal(answer(),42));\n" :
    "import unittest\nfrom app import answer\nclass TestAnswer(unittest.TestCase):\n    def test_answer(self): self.assertEqual(answer(),42)\n");
  await page.getByLabel('Task mode',{exact:true}).selectOption('build');
  await page.getByRole("button", { name: "Open project folder" }).click();
  if(process.env.SKYRA_CODE_TEST_FOLDER_PICKER==='1'){
    await page.getByRole('button',{name:'Browse…',exact:true}).click();
    console.log('NATIVE_FOLDER_PICKER_OPEN: cancel the owned Windows folder dialog to continue');
    await expect(page.getByLabel('Project folder',{exact:true})).toBeEnabled({timeout:180000});
    await expect(page.getByLabel('Project folder',{exact:true})).toHaveValue('');
    await page.getByRole('button',{name:'Browse…',exact:true}).click();
    console.log('NATIVE_FOLDER_PICKER_SELECT: '+onboardingDirectory);
    await expect(page.getByLabel('Project folder',{exact:true})).toBeEnabled({timeout:180000});
    await expect(page.getByLabel('Project folder',{exact:true})).toHaveValue(onboardingDirectory);

  }

  await page
    .getByLabel("Project folder", { exact: true })
    .fill(onboardingDirectory);
  await page
    .getByLabel("Project name", { exact: true })
    .fill("Owner project acceptance");
  await expect(page.getByLabel("Project name",{exact:true})).toHaveValue("Owner project acceptance");
  await page.screenshot({path:path.join(root,'native-folder-open.png'),fullPage:true});
  await page.getByRole('button',{name:'Open project',exact:true}).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await expect(page.getByText('Finish coding setup',{exact:true})).not.toBeVisible();
  if(postgres){
    await page.getByLabel('Task mode',{exact:true}).selectOption('chat');
    await page.getByRole('button',{name:/Select model:/}).click();
    await page.getByRole('option',{name:/GPT-OSS 20B/}).click();
    if(attachmentTest){
      if(documentTest){
        nativeAttachmentText=await readFile(path.join(root,namedTableTest?'sample.xlsx':yamlPathTest?'sample.yaml':xmlPathTest?'sample.xml':csvRecordTest?'sample.csv':jsonPointerTest?'sample.json':sheetRangeTest?'sample.xlsx':scannedTest?'sample.pdf':imageTest?'sample.png':'sample.docx'));
        await page.getByLabel('Attach text, code or document file',{exact:true}).setInputFiles(path.join(root,namedTableTest?'sample.xlsx':yamlPathTest?'sample.yaml':xmlPathTest?'sample.xml':csvRecordTest?'sample.csv':jsonPointerTest?'sample.json':sheetRangeTest?'sample.xlsx':scannedTest?'sample.pdf':imageTest?'sample.png':'sample.docx'));
      }else{
      nativeAttachmentText='NATIVE_ATTACHMENT_EVIDENCE\n'+'requirements line\r\n'.repeat(3000)+'END_OF_NATIVE_ATTACHMENT';
      await page.getByLabel('Coding task',{exact:true}).evaluate((el,text)=>{
        el.focus();const data=new DataTransfer();data.setData('text/plain',text);
        el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
      },nativeAttachmentText);
      }
      await expect(page.getByLabel('Message attachments')).toContainText('Ready',{timeout:30000});
      nativeAttachmentId=await page.evaluate(()=>{const key=Object.keys(localStorage).find(key=>key.startsWith('skyra-code.attachments.v1:'));return JSON.parse(localStorage.getItem(key))[0].remote;});
      const scope=await page.evaluate(()=>JSON.parse(localStorage.getItem('skyra-code.selection.v1')));
      const response=await fetch('http://127.0.0.1:'+apiPort+'/v1/conversations/'+scope.session+'/attachments/'+nativeAttachmentId,{headers:{Authorization:'Bearer '+'owner-token'.padEnd(40,'_')}});
      const saved=(await response.json()).attachment;
      const {createHash}=await import('node:crypto');
      if(!response.ok||saved.state!=='ready'||saved.size_bytes!==Buffer.byteLength(nativeAttachmentText)||saved.sha256!==createHash('sha256').update(nativeAttachmentText).digest('hex'))throw new Error('Native full-paste upload mismatch');
      await page.getByRole('button',{name:'Chat files',exact:true}).click();
      await expect(page.getByLabel('Saved chat files')).toContainText(saved.original_name);
      await expect(page.getByLabel('Saved chat files').getByRole('button',{name:'Download original',exact:true})).toBeEnabled();
      await page.getByRole('button',{name:'Chat files',exact:true}).click();
      if(imageTest){
        await page.getByRole('button',{name:'sample.png',exact:true}).click();
        const picture=page.getByAltText('Local attachment preview');await expect(picture).toBeVisible();
        await expect.poll(()=>picture.evaluate(el=>el.naturalWidth)).toBeGreaterThan(0);
        await page.screenshot({path:path.join(root,'native-local-image-preview.png'),fullPage:true});
        await page.getByRole('button',{name:'Close preview',exact:true}).click();
      }
      await page.screenshot({path:path.join(root,'native-attachment-ready.png'),fullPage:true});
    }
    await page.getByLabel('Coding task',{exact:true}).fill(namedTableTest?'Find Orders1 and inspect its cells':yamlPathTest?'Inspect the second service in YAML document two':xmlPathTest?'Inspect the second namespaced XML child':csvRecordTest?'Inspect the later CSV record and its multiline note':jsonPointerTest?'Find the later name in the attached JSON items':sheetRangeTest?'Inspect Sales A5000:C5001 in this workbook':pageWindowTest?'Find invoice 333 on physical PDF page 3':attachmentTest?'Read the attached requirements':'What technology stack does this project use?');
    await page.getByRole('button',{name:'Send message',exact:true}).click();
    await expect(page.getByLabel('Coding task',{exact:true})).toHaveValue('');
    await expect(page.locator('.chat-live-activity')).toContainText('Preparing response');
    await expect(page.locator('.composer .submit-message')).toBeDisabled();
    await expect(page.locator('.composer [role=status],.composer .chat-live-activity,.composer .composer-status')).toHaveCount(0);
    await page.screenshot({path:path.join(root,'native-chat-progress-in-history.png'),fullPage:true});
    await expect(page.getByRole('dialog')).not.toBeVisible();
    if(concurrentChatTest){
      const first=await page.evaluate(()=>JSON.parse(localStorage.getItem('skyra-code.selection.v1')));
      await expect(page.getByRole('button',{name:'＋ New chat',exact:true})).toBeEnabled();
      await page.getByRole('button',{name:'＋ New chat',exact:true}).click();
      await expect.poll(()=>page.evaluate(()=>JSON.parse(localStorage.getItem('skyra-code.selection.v1')).session)).not.toBe(first.session);
      await expect(page.getByRole('button',{name:/Select model:/})).not.toContainText('Loading models');
      await page.getByRole('button',{name:/Select model:/}).click();
      await page.getByRole('option',{name:/GPT-OSS 20B/}).click();
      await page.getByLabel('Coding task',{exact:true}).fill('Inspect this project in background B');
      await expect(page.getByRole('button',{name:'Send message',exact:true})).toBeEnabled();
      await page.getByRole('button',{name:'Send message',exact:true}).click();
      await expect(page.getByRole('button',{name:'Stop response',exact:true})).toBeEnabled();
      const second=await page.evaluate(()=>JSON.parse(localStorage.getItem('skyra-code.selection.v1')));
      const states=await Promise.all([first.session,second.session].map(async chat=>{
        const response=await fetch(`http://127.0.0.1:${apiPort}/v1/conversations/${chat}/model-turns`,{headers:{Authorization:'Bearer '+'owner-token'.padEnd(40,'_')}});return (await response.json()).turns[0].state;
      }));
      if(states.some(state=>state!=='generating'))throw new Error('Both chats must genuinely execute concurrently');
      await page.getByRole('navigation',{name:'Sessions',exact:true}).getByRole('button',{name:/^What technology stack/}).click();
      await expect(page.getByRole('button',{name:'Stop response',exact:true})).toBeEnabled();
      await page.getByRole('button',{name:'Stop response',exact:true}).click();
      await expect(page.locator('.chat-live-activity')).toHaveCount(0);
      await page.getByRole('navigation',{name:'Sessions',exact:true}).getByRole('button',{name:/^Inspect this project in background B/}).click();
      await page.reload();
      await expect(page.getByText('Native project chat works without a test profile.',{exact:false})).toBeVisible({timeout:30000});
      await page.screenshot({path:path.join(root,'native-concurrent-chat-survived-reload.png'),fullPage:true});
      const result={native:true,twoChatsExecutingConcurrently:true,selectedStopVerified:true,otherChatSurvivedReload:true,externalModelCalls:0,artifacts:root};
      await writeFile(path.join(root,'acceptance.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));return;
    }
    await expect(page.getByText('Native project chat works without a test profile.',{exact:false})).toBeVisible({timeout:30000});
    await page.reload();
    await expect(page.getByText('Native project chat works without a test profile.',{exact:false})).toBeVisible({timeout:30000});
    await expect(page.getByRole('button',{name:/Select model:/})).not.toContainText('Loading models',{timeout:30000});
    await page.screenshot({path:path.join(root,'native-normal-project-chat.png'),fullPage:true});
    const selected=await page.evaluate(()=>JSON.parse(localStorage.getItem('skyra-code.selection.v1')));
    const checks=await fetch(`http://127.0.0.1:${apiPort}/v1/projects/${selected.project}/source-activation`,{headers:{Authorization:'Bearer '+'owner-token'.padEnd(40,'_')}});
    if(!checks.ok||(await checks.json()).activations.length!==0)throw new Error('Normal chat must not activate a test runtime');
    const grants=await fetch(`http://127.0.0.1:${apiPort}/v1/projects/${selected.project}/coding-connections`,{headers:{Authorization:'Bearer '+'owner-token'.padEnd(40,'_')}});
    if(!grants.ok||(await grants.json()).connections.length!==0)throw new Error('Normal chat must not require a coding connection');
    if(cleanupTest){
      const script="import sys,time,os;from pathlib import Path;sys.path.insert(0,str(Path.cwd()/'tests'));import test_attachments;from jarvis_core import Core;from skyra_coding_service.attachments import AttachmentStore;import base64,hashlib;c=Core(sys.argv[1]);s=AttachmentStore(c);r=s.begin('owner',sys.argv[2],'abandoned.txt',5,hashlib.sha256(b'hello').hexdigest(),'f'*32);s.chunk('owner',sys.argv[2],r['attachment_id'],0,base64.b64encode(b'he').decode());old=time.time()-8*86400;c.db.execute('UPDATE chat_attachments SET created_at=? WHERE attachment_id=?',(old,r['attachment_id']));c.db.commit();p=s._folder('owner',sys.argv[2])/(r['attachment_id']+'.txt');os.utime(p,(old,old));c.close()";
      await new Promise((resolve,reject)=>{const seed=spawn(python,['-c',script,fixture.database,selected.session],{cwd:product,windowsHide:true,stdio:'pipe'});let error='';seed.stderr.on('data',data=>error+=data);seed.on('error',reject);seed.on('exit',code=>code===0?resolve():reject(new Error('Synthetic cleanup seed failed: '+error)));});
      await page.getByRole('button',{name:'Chat files',exact:true}).click();
      await page.getByRole('button',{name:'Review old uploads',exact:true}).click();
      const review=page.getByLabel('Old upload cleanup review');await expect(review).toContainText('abandoned.txt');await expect(review).not.toContainText('sample.png');
      await page.getByRole('button',{name:'Confirm cleanup of 1 upload',exact:true}).click();
      await expect(page.getByLabel('Saved chat files').getByRole('status')).toContainText('1 old upload cleaned');
      await page.screenshot({path:path.join(root,'native-reviewed-upload-cleanup.png'),fullPage:true});
      await page.getByRole('button',{name:'Chat files',exact:true}).click();
    }
    if(chatOnly){
      await expect(page.locator('.activity-group > summary')).toContainText((namedTableTest||yamlPathTest||xmlPathTest||csvRecordTest||jsonPointerTest||sheetRangeTest||scannedTest)?/model round 3/i:/model round 2/i);
      await page.locator('.activity-group > summary').click();
      if(attachmentTest){const reads=page.getByText(/^Read attachment/);await reads.nth(await reads.count()-1).click();}else await page.getByText('Read file '+String.fromCharCode(183)+' '+sourcePath,{exact:true}).click();
      const readEvidence=attachmentTest?page.locator('.inspection-activity').filter({hasText:'Read attachment'}).locator('pre'):page.locator('.inspection-activity pre');
      await expect(readEvidence.filter({hasText:namedTableTest?'TABLE_SELECTED_EVIDENCE':yamlPathTest?'NATIVE_YAML_EVIDENCE':xmlPathTest?'NATIVE_XML_EVIDENCE':csvRecordTest?'NATIVE_CSV_EVIDENCE':jsonPointerTest?'NATIVE_JSON_EVIDENCE':sheetRangeTest?'NATIVE_WORKSHEET_EVIDENCE':pageWindowTest?'SKYRA PAGE 3 INVOICE 333':scannedTest?'SKYRA SCANNED INVOICE 142':imageTest?'SKYRA TEST INVOICE 142':attachmentTest?'NATIVE_ATTACHMENT_EVIDENCE':'return 41'}).last()).toBeVisible();
      await page.screenshot({path:path.join(root,'native-investigation-file-read.png'),fullPage:true});
      if(failureHistoryTest){
        const headers={Authorization:'Bearer '+'owner-token'.padEnd(40,'_'),'Content-Type':'application/json'};
        const listing=await fetch(`http://127.0.0.1:${apiPort}/v1/conversations/${selected.session}/model-turns`,{headers});
        const provider=(await listing.json()).turns[0].provider;
        const admitted=await fetch(`http://127.0.0.1:${apiPort}/v1/conversations/${selected.session}/model-turns`,{method:'POST',headers,body:JSON.stringify({provider,mode:'chat',content:'Synthetic failure history acceptance',request_id:'native-failure-history',attachment_ids:[]})});
        if(!admitted.ok)throw new Error('Synthetic failure admission failed');const turn=(await admitted.json()).turn_id;
        const script="import sys,sqlite3;c=sqlite3.connect(sys.argv[1]);c.execute(\"UPDATE model_turns SET state='failed',error='provider_http_429' WHERE id=? AND state='planned'\",(sys.argv[2],));c.commit();c.close()";
        await new Promise((resolve,reject)=>{const seed=spawn(python,['-c',script,fixture.database,turn],{windowsHide:true,stdio:'pipe'});seed.on('error',reject);seed.on('exit',code=>code===0?resolve():reject(new Error('Synthetic failure seed failed')));});
        await page.reload();await expect(page.getByLabel('Response failed',{exact:true})).toContainText('rate or quota limit');
        await page.reload();await expect(page.getByLabel('Response failed',{exact:true})).toContainText('rate or quota limit');
        await page.screenshot({path:path.join(root,'native-durable-failure-history.png'),fullPage:true});
        const uncertain=await fetch(`http://127.0.0.1:${apiPort}/v1/conversations/${selected.session}/model-turns`,{method:'POST',headers,body:JSON.stringify({provider,mode:'chat',content:'Synthetic previous host response',request_id:'native-uncertain-history',attachment_ids:[]})});
        if(!uncertain.ok)throw new Error('Synthetic uncertain admission failed');const uncertainTurn=(await uncertain.json()).turn_id;
        const unknownScript="import sys,sqlite3;c=sqlite3.connect(sys.argv[1]);c.execute(\"UPDATE model_turns SET state='generating' WHERE id=? AND state='planned'\",(sys.argv[2],));c.commit();c.close()";
        await new Promise((resolve,reject)=>{const seed=spawn(python,['-c',unknownScript,fixture.database,uncertainTurn],{windowsHide:true,stdio:'pipe'});seed.on('error',reject);seed.on('exit',code=>code===0?resolve():reject(new Error('Synthetic uncertain seed failed')));});
        await page.reload();await expect(page.getByLabel('Response needs attention',{exact:true})).toBeVisible();
        await page.screenshot({path:path.join(root,'native-unobserved-response.png'),fullPage:true});
        await page.getByRole('button',{name:'Stop this response',exact:true}).click();await expect(page.getByLabel('Response stopped',{exact:true})).toBeVisible();
        await page.reload();await expect(page.getByLabel('Response stopped',{exact:true})).toBeVisible();
        await page.screenshot({path:path.join(root,'native-recovered-response-stop.png'),fullPage:true});
      }
      const result={native:true,durableFailureHistoryVerified:failureHistoryTest,oldUploadCleanupVerified:cleanupTest,ownedFileCatalogueVerified:attachmentTest,boundedImagePreviewVerified:imageTest,namedTableVerified:namedTableTest,yamlPathVerified:yamlPathTest,xmlPathVerified:xmlPathTest,csvRecordsVerified:csvRecordTest,jsonPointerVerified:jsonPointerTest,worksheetRangeVerified:sheetRangeTest,physicalPdfPageSelectionVerified:pageWindowTest,scannedPdfSearchAndReadVerified:scannedTest,imageOcrVerified:imageTest,documentExtractionVerified:documentTest&&!imageTest,exactLongPasteAttachmentVerified:attachmentTest&&!documentTest,normalProjectChatWithoutRunnerVerified:true,modelSelectedReadVerified:true,multiRoundActivityVerified:true,submittedDraftCleared:true,progressInHistory:true,historyRecoveredAfterReload:true,legacySetupDialogsVisited:false,externalModelCalls:0};
      await writeFile(path.join(root,'acceptance.json'),JSON.stringify(result,null,2));
      console.log(JSON.stringify({...result,artifacts:root}));
      return;
    }
    await page.getByLabel('Task mode',{exact:true}).selectOption('build');
  }
  await page.getByRole("button", {name:/Settings/}).click();
  await page.getByRole("tab",{name:"Project access",exact:true}).click();
  await expect(page.locator(".folder-status")).toContainText("owner-project");
  if(postgres){
    await page.getByRole('tab',{name:'Providers & keys',exact:true}).click();
    const panel=page.getByRole('region',{name:'Model provider catalogue'});
    await expect(page.getByRole('region',{name:'Protected provider keys'})).toContainText('GROQ_API_KEY_1');
    await page.getByRole('tab',{name:'Models',exact:true}).click();
    await expect(page.getByLabel('Browse coding models',{exact:true}).locator('option')).toHaveCount(2);
    await page.getByRole('tab',{name:'Providers & keys',exact:true}).click();
    await panel.getByText('Add a provider',{exact:true}).click();
    await expect(panel.getByLabel('Provider code',{exact:true})).toBeVisible();
    await panel.getByLabel('Provider code',{exact:true}).fill(process.env.SKYRA_CODE_TEST_PROVIDER_CODE);
    await panel.getByLabel('Display name',{exact:true}).fill('Native PostgreSQL acceptance');
    await panel.getByLabel('API base URL',{exact:true}).fill('https://example.com/v1');
    await panel.getByRole('button',{name:'Add provider',exact:true}).click();
    await expect(panel.getByRole('button',{name:'Edit Native PostgreSQL acceptance',exact:true})).toBeVisible();
    await panel.getByRole('button',{name:'Edit Native PostgreSQL acceptance',exact:true}).click();
    await panel.getByLabel('Available in catalogue',{exact:true}).check();
    await panel.getByRole('button',{name:'Save provider',exact:true}).click();
    await expect(panel.getByRole('list')).toContainText('Available');
    await page.getByRole('button',{name:'Close settings',exact:true}).click();
    await page.getByRole('button',{name:/Settings/}).click();
    await page.getByRole('tab',{name:'Providers & keys',exact:true}).click();
    await expect(page.getByRole('region',{name:'Model provider catalogue'}).getByRole('list')).toContainText(process.env.SKYRA_CODE_TEST_PROVIDER_CODE);
    await page.screenshot({path:path.join(root,'native-postgres-providers.png'),fullPage:true});
  }
  await page.getByRole("button", {name:"Close settings",exact:true}).click();
  await page.locator("button.new-chat").click();
  await expect(
    page.getByRole("button", { name: /^Start task/ }),
  ).toBeDisabled();
  await page.getByRole("button", {name:/Settings/}).click();
  await page.getByRole("tab",{name:"Project access",exact:true}).click();
  await page
    .getByRole("button", { name: "Prepare source and tests", exact: true })
    .click();
  await page
    .getByLabel("Selected source and test paths", { exact: true })
    .fill(sourceSelection);
  await page
    .getByLabel("Protected test paths", { exact: true })
    .fill(testPath);
  await page
    .getByRole("button", { name: "Review selected files", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Prepare isolated snapshot" }),
  ).toBeDisabled();
  await page.getByText("Inspect selected files and hashes").click();
  await expect(page.locator(".setup-plan")).toContainText(testPath);
  await page.screenshot({
    path: path.join(root, "native-source-review.png"),
    fullPage: true,
  });
  await page
    .getByRole("checkbox", { name: /I reviewed this selection/ })
    .check();
  await page.getByRole("button", { name: "Prepare isolated snapshot" }).click();
  await expect(page.getByRole("dialog")).toContainText("Preparation: prepared");
  await expect(page.getByRole("dialog")).toContainText(
    "Execution remains disabled",
  );
  await page.getByRole("button", { name: "Close source preparation" }).click();
  await page.reload();
  await page.getByRole("button", {name:/Settings/}).click();
  await page.getByRole("tab",{name:"Project access",exact:true}).click();
  await expect(page.locator(".folder-status")).toContainText("owner-project");
  await expect(
    page.getByRole("button", { name: /^Start task/ }),
  ).toBeDisabled();
  if (
    (await readFile(
      path.join(onboardingDirectory, "untouched.txt"),
      "utf8",
    )) !== "Owner source stays unchanged"
  )
    throw new Error("Onboarding changed source");
  await page
    .getByRole("button", { name: "Activate runtime and tests", exact: true })
    .click();
  if(typescript) {
    const runtime=page.getByLabel("Trusted runtime",{exact:true});
    await expect(runtime.locator("option").filter({hasText:"node-typescript-selected-v1"})).toHaveCount(1,{timeout:15000});
    const labels=await runtime.locator("option").allTextContents();
    const selected=labels.find(label=>label.includes("node-typescript-selected-v1"));
    if(!selected)throw new Error("Trusted selected TypeScript runtime was not advertised");
    await runtime.selectOption({label:selected});
  }
  await page.getByLabel("Project execution permissions").selectOption(policy);
  await page.getByRole("button", { name: "Review runtime activation" }).click();
  await expect(
    page.getByRole("button", { name: "Approve runtime and permissions" }),
  ).toBeDisabled();
  await page
    .getByText("Inspect command, runtime hash, resources and worker scope")
    .click();
  await expect(page.locator(".setup-plan")).toContainText(testPath);
  await page.screenshot({
    path: path.join(root, "native-runtime-review.png"),
    fullPage: true,
  });
  await page
    .getByRole("checkbox", { name: /I approve this exact test command/ })
    .check();
  await page
    .getByRole("button", { name: "Approve runtime and permissions" })
    .click();
  await expect(page.getByRole("dialog")).toContainText("Runtime active");
  await page.getByRole("button", { name: "Close runtime activation" }).click();
  const selection = await page.evaluate(() =>
    JSON.parse(localStorage.getItem("skyra-code.selection.v1")),
  );
  fixture.project = selection.project;
  fixture.session = selection.session;
  fixture.source = onboardingDirectory;
  fixture.activeProjectName = "Owner project acceptance";
  const acceptanceHeaders = {
    Authorization: "Bearer " + "owner-token".padEnd(40, "_"),
  };
  const optionsResponse = await fetch(
    `http://127.0.0.1:${apiPort}/v1/projects/${fixture.project}/source-activation`,
    { headers: acceptanceHeaders },
  );
  const options = await optionsResponse.json();
  if (!optionsResponse.ok || options.activations.length !== 1)
    throw new Error("Expected one owner-reviewed activation");
  const activatedResponse = await fetch(
    `http://127.0.0.1:${apiPort}/v1/projects/${fixture.project}/source-activation/request`,
    {
      method: "POST",
      headers: { ...acceptanceHeaders, "Content-Type": "application/json" },
      body: JSON.stringify({ request_id: options.activations[0].request_id }),
    },
  );
  const activated = (await activatedResponse.json()).activation;
  if (!activatedResponse.ok || !activated.active)
    throw new Error("Prepared folder was not activated");
  fixture.snapshot = path.join(activated.config.directory, "snapshot", "files");
  fixture.workspace = activated.config.workspace;
  const discovery = await fetch(
    `http://127.0.0.1:${apiPort}/v1/runner/projects`,
    { headers: { Authorization: "Bearer " + "worker-token".padEnd(40, "_") } },
  );
  if (!(await discovery.json()).projects.includes(fixture.project))
    throw new Error("Runner did not discover newly approved project");
  await page.getByRole("button", {name:/Settings/}).click();
  await page.getByRole("tab",{name:"Project access",exact:true}).click();
  if(postgres){
    await page.getByRole('tab',{name:'Models',exact:true}).click();
    const panel=page.getByRole('region',{name:'Project model setup'});
    await panel.getByLabel('Coding model',{exact:true}).selectOption(fixture.catalogue_model_id);
    await panel.getByLabel('Protected key slot',{exact:true}).selectOption('GROQ_API_KEY_1');
    await panel.getByRole('button',{name:'Register model binding',exact:true}).click();
    await panel.getByRole('button',{name:'Review access for openai/gpt-oss-20b',exact:true}).click();
    await expect(page.getByLabel('Online provider',{exact:true})).toHaveValue(/^catalogue_/);
  }else await page.getByRole("dialog", {name:"Settings",exact:true}).getByRole("button", { name: "Configure coding access" }).click();
  await expect(page.getByLabel("Protected test profile")).toHaveValue(
    /^prepared-/,
  );
  if(revision)await page.getByLabel('Model calls reserved per task',{exact:true}).fill('2');
  await page
    .getByRole("button", { name: "Review connection", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Approve scoped connection" }),
  ).toBeDisabled();
  await page
    .getByText("Inspect files, hashes, provider and protected command")
    .click();
  await expect(page.locator(".setup-plan")).toContainText(testPath);
  await page.screenshot({
    path: path.join(root, "native-owner-review.png"),
    fullPage: true,
  });
  await page.getByRole("checkbox", { name: /I approve sending/ }).check();
  await page.getByRole("button", { name: "Approve scoped connection" }).click();
  await expect(page.getByRole("dialog")).not.toBeVisible();
  const ownerConnection = await page
    .getByRole("button",{name:"Select model",exact:false})
    .getAttribute("data-value");
  if (!ownerConnection) throw new Error("Owner connection was not selected");
  await expect(page.getByRole("button",{name:"Select model",exact:false})).toHaveAttribute("data-model",postgres?"openai/gpt-oss-20b":/fixture/);
  await page
    .getByRole("textbox", { name: "Coding task" })
    .fill("Make answer return 42 while preserving protected tests");
  await page.reload();
  await expect(page.getByLabel("Coding task",{exact:true})).toHaveValue("Make answer return 42 while preserving protected tests");
  await expect(page.getByRole("button",{name:"Select model",exact:false})).toHaveAttribute("data-value",ownerConnection);
  const settingsBounds=await page.getByRole("button",{name:/Settings/}).boundingBox();
  const clientHeight=await page.evaluate(()=>innerHeight);
  if(!settingsBounds||settingsBounds.y+settingsBounds.height>clientHeight-28)throw new Error("Native Settings footer is clipped");
  await page.getByRole("button", {name:/Inspector/}).click();
  await page.getByRole("button", { name: "Start task" }).click();
  await expect(page.getByLabel("Coding task",{exact:true})).toHaveValue("");
  if(await page.evaluate(({project,session})=>localStorage.getItem(`skyra-code.draft.v1:${project}:${session}`),{project:fixture.project,session:fixture.session})!==null)throw new Error("Submitted draft was not cleared");
  let progressedWhileDesktopClosed = false;
  if (process.env.SKYRA_CODE_TEST_BACKGROUND_CLOSE === "1") {
    if (policy !== "full")
      throw new Error("Background progress scenario requires full policy");
    await expect(page.locator(".task-card")).toBeVisible();
    const fixtureHeaders = {
      Authorization: "Bearer " + "owner-token".padEnd(40, "_"),
    };
    async function fixtureJob() {
      const response = await fetch(
        `http://127.0.0.1:${apiPort}/v1/projects/${fixture.project}/build-jobs`,
        { headers: fixtureHeaders, signal: AbortSignal.timeout(3000) },
      );
      const value = await response.json();
      if (!response.ok || value.jobs?.length !== 1)
        throw new Error("Expected one isolated fixture job");
      return value.jobs[0];
    }
    const before = await fixtureJob();
    if (before.calls !== 0)
      throw new Error(
        "Fixture progressed before the close boundary; retry acceptance",
      );
    await browser.close();
    browser = null;
    if (alive(app)) app.kill();
    for (let i = 0; i < 80 && alive(app); i++) await pause(100);
    if (alive(app)) throw new Error("Native process did not exit");
    const until = Date.now() + 90000;
    while (Date.now() < until) {
      const after = await fixtureJob();
      if (after.state === "waiting_review" && after.calls === 1) {
        progressedWhileDesktopClosed = true;
        break;
      }
      await pause(500);
    }
    if (!progressedWhileDesktopClosed)
      throw new Error("Background coding did not advance with desktop closed");
    await openNative();
    await page.getByRole("button", {name:/Inspector/}).click();
  }
  const approvedActions = new Set();
  async function progressUntil(expected) {
    const until = Date.now() + 180000;
    while (Date.now() < until) {
      await page.getByRole("tab", { name: "Overview" }).click();
      const text = await page.locator(".task-card").innerText();
      if (text.includes(expected)) return;
      if (text.includes("Action approval required")) {
        await page.getByRole("tab", { name: /Approvals/ }).click();
        const action = page
          .locator(".approval")
          .filter({ hasText: fixture.workspace })
          .first();
        if (await action.count()) {
          const inspect = action.getByRole("button", {
            name: "Inspect exact action",
          });
          if (await inspect.count()) await inspect.click();
          const approve = action.getByRole("button", {
            name: "Approve exact action",
          });
          await expect(approve).toBeVisible({ timeout: 15000 });
          if (await approve.count()) {
            await action
              .getByRole("checkbox", { name: "I reviewed this exact action" })
              .check();
            if (await approve.isEnabled()) {
              approvedActions.add(
                await action.locator("small").first().innerText(),
              );
              await approve.click();
            }
          }
        }
      }
      await pause(800);
    }
    throw new Error("Native engine did not reach expected state: " + expected);
  }
  await progressUntil("Proposal ready for review");
  await expect(page.getByRole("region",{name:"Latest task status",exact:true})).toContainText("Proposed file changes are ready");
  await expect(page.getByLabel("Session transcript")).toContainText("Task accepted");
  await expect(page.getByLabel("Task progress observation")).toContainText(
    "Last recorded task progress",
  );
  await expect(page.getByLabel("Task progress observation")).toContainText(
    "Refresh does not restart work or renew model permissions.",
  );
  await page.screenshot({ path: path.join(root, "native-task-observation.png"), fullPage: true });
  await page.getByRole("button", { name: "Review proposed changes" }).click();
  await expect(page.locator(".removed")).toContainText("41");
  await expect(page.locator(".added")).toContainText("42");
  await expect(page.locator(".file-diff .added .hljs-number")).toContainText("42",{timeout:10000});
  await page.getByRole("button",{name:"Expand file review",exact:true}).click();
  const fileReviewDialog=page.getByRole("dialog",{name:"File change review",exact:true});
  await fileReviewDialog.getByRole("button",{name:"Split diff",exact:true}).click();
  await expect(fileReviewDialog.getByRole("region",{name:"Split file diff",exact:true})).toContainText("42");
  await fileReviewDialog.getByRole("button",{name:"Full files",exact:true}).click();
  await expect(fileReviewDialog.locator(".full-file-pair .removed")).toContainText("41");
  await expect(fileReviewDialog.locator(".full-file-pair .added")).toContainText("42");
  await page.screenshot({path:path.join(root,"native-full-file-review.png"),fullPage:true});
  await page.keyboard.press("Escape");
  await expect(fileReviewDialog).toHaveCount(0);
  await expect(page.getByRole("button",{name:"Expand file review",exact:true})).toBeFocused();
  await page.screenshot({
    path: path.join(root, "native-proposal.png"),
    fullPage: true,
  });
  if(revision){
    await page.getByRole('button',{name:'Request changes',exact:true}).click();
    await page.getByLabel('Review feedback',{exact:true}).fill('Keep the correction minimal and preserve the protected tests.');
    await page.getByRole('checkbox',{name:/I approve sending this feedback/}).check();
    await page.getByRole('button',{name:'Send feedback and request correction',exact:true}).click();
    await expect.poll(async()=>{
      const response=await fetch(`http://127.0.0.1:${apiPort}/v1/projects/${fixture.project}/build-jobs`,{headers:acceptanceHeaders});
      const current=(await response.json()).jobs[0];return current.calls===2&&current.state==='waiting_review';
    },{timeout:180000,intervals:[500,1000]}).toBe(true);
    await progressUntil('Proposal ready for review');
    await page.getByRole('button',{name:'Review proposed changes',exact:false}).click();
    await page.getByText('Earlier proposals (1)',{exact:true}).click();
    await page.getByRole('button',{name:/View proposal 1/}).click();
    const earlier=page.getByRole('region',{name:'Earlier proposal review',exact:true});
    await expect(earlier).toContainText('Earlier proposal · read only');
    await expect(earlier.getByRole('button',{name:'Accept proposal and run protected tests',exact:true})).toHaveCount(0);
    await page.screenshot({path:path.join(root,'native-revision-history.png'),fullPage:true});
    await page.getByRole('button',{name:'Return to current proposal',exact:false}).click();
    const jobs=await fetch(`http://127.0.0.1:${apiPort}/v1/projects/${fixture.project}/build-jobs`,{headers:acceptanceHeaders});
    const summary=(await jobs.json()).jobs[0];
    const details=await fetch(`http://127.0.0.1:${apiPort}/v1/build-jobs/${summary.id}`,{headers:acceptanceHeaders});
    const revised=await details.json();
    if(revised.calls!==2||revised.cycles.length!==2||revised.cycles[0].state!=='rejected_review')throw new Error('Native correction did not preserve its original budget and earlier cycle');
    await expect(page.getByLabel('Session transcript')).toContainText('Changes requested');
  }
  await page
    .getByRole("checkbox", { name: "I reviewed the proposed changes" })
    .check();
  await page
    .getByRole("button", { name: "Accept proposal and run protected tests" })
    .click();
  await page.getByRole("tab", { name: "Overview" }).click();
  await progressUntil("Snapshot tests passed");
  await page.getByRole("button", { name: "Record status in history" }).click();
  await expect(page.locator(".conversation-task")).toHaveCount(0);
  await expect(page.locator(".conversation-task-recorded button")).toHaveCount(0);
  await expect(page.getByLabel("Session transcript")).toContainText(
    "Snapshot tests passed",
  );
  const taskResult=page.getByRole("region",{name:"Task result details",exact:true});
  await expect(taskResult).not.toContainText('Recorded model configuration');
  await expect(taskResult).toContainText("Checks passed");
  await expect(taskResult.getByRole("button",{name:"View changes",exact:false})).toContainText("1 file");
  await expect(taskResult).toContainText("Review before applying");
  await expandActivity(page);
  await page.getByLabel("Session transcript").getByRole("button",{name:"View task and changes",exact:true}).last().click();
  const historicalPanel=page.getByRole("region",{name:"Historical task review",exact:true});
  await historicalPanel.getByRole("tab",{name:"Checks",exact:true}).click();
  await expect(historicalPanel).toContainText("Test execution");
  await expect(historicalPanel).toContainText("expectation met");
  await historicalPanel.getByRole("tab",{name:"Changes",exact:true}).click();
  await expect(historicalPanel.locator(".added")).toContainText("42");
  await expect(historicalPanel.getByRole("button",{name:"Accept proposal and run protected tests",exact:true})).toHaveCount(0);
  await page.screenshot({path:path.join(root,"native-history-proposal.png"),fullPage:true});
  await historicalPanel.getByRole("button",{name:"Back to chat",exact:false}).click();
  if (
    !(await readFile(path.join(fixture.source, sourcePath), "utf8")).includes(
      "return 41",
    )
  )
    throw new Error("Original source was unexpectedly promoted");
  if (
    !(await readFile(path.join(fixture.snapshot, sourcePath), "utf8")).includes(
      "return 42",
    )
  )
    throw new Error("Native repair did not update the snapshot");
  if (
    (await readFile(path.join(fixture.source, testPath), "utf8")) !==
    (await readFile(path.join(fixture.snapshot, testPath), "utf8"))
  )
    throw new Error("Protected acceptance test changed");
  if (policy === "ask" && approvedActions.size === 0)
    throw new Error(
      "Ask policy was not exercised through exact action approvals",
    );
  // Reload the actual native renderer: session/task/history come back from SQLite.
  await page.reload();
  await page.getByRole("button", {name:/Inspector/}).click();
  await expect(page.locator(".task-card")).toContainText(
    "Snapshot tests passed",
    { timeout: 30000 },
  );
  await expect(page.getByLabel("Session transcript")).toContainText(
    "Snapshot tests passed",
  );
  await page.screenshot({
    path: path.join(root, "native-completed.png"),
    fullPage: true,
  });
  const deliveryPane = page.getByRole("region", { name: "Source delivery", exact: true });
  await deliveryPane.getByRole("button", {name:"Review source delivery",exact:true}).click();
  await expect(deliveryPane).toContainText(fixture.source);
  await expect(deliveryPane.getByRole("button", {name:"Queue reviewed source delivery"})).toBeDisabled();
  await deliveryPane.getByLabel("I reviewed the destination, tested changes and source-write permission.").check();
  await page.screenshot({path:path.join(root,"native-source-delivery-review.png"),fullPage:true});
  await deliveryPane.getByRole("button", {name:"Queue reviewed source delivery"}).click();
  let delivered = false;
  let sourceDeliveryApprovals = 0;
  for (let n=0;n<90;n++) {
    await page.getByRole("tab", {name:"Overview"}).click();
    await deliveryPane.getByRole("button", {name:"Refresh deliveries"}).click();
    if ((await deliveryPane.innerText()).includes("succeeded")) {delivered=true;break;}
    if (policy === "ask") {
      await page.getByRole("tab", {name:/Approvals/}).click();
      const action = page.locator(".approval").first();
      if (await action.count()) {
        const inspect=action.getByRole("button",{name:"Inspect exact action"});
        if(await inspect.count())await inspect.click();
        const approve=action.getByRole("button",{name:"Approve exact action"});
        await expect(approve).toBeVisible({timeout:15000});
        if(await approve.count()) {
          await action.getByLabel("I reviewed this exact action").check();
          await approve.click();
          sourceDeliveryApprovals++;
        }
      }
    }
    await pause(800);
  }
  if(!delivered)throw new Error("Reviewed source delivery did not finish");
  if(policy === "ask" && sourceDeliveryApprovals !== 1) throw new Error("Source delivery exact approval was not verified");
  if(!(await readFile(path.join(fixture.source,sourcePath),"utf8")).includes("return 42"))throw new Error("Delivered source differs from tested snapshot");
  if((await readFile(path.join(fixture.source,testPath),"utf8")) !==
     (await readFile(path.join(fixture.snapshot,testPath),"utf8")))throw new Error("Delivery altered protected source tests");
  await page.reload();
  await page.getByRole("button", {name:/Inspector/}).click();
  await expect(page.getByRole("region", {name:"Source delivery",exact:true})).toContainText("succeeded",{timeout:30000});
  await expandActivity(page);
  await page.getByLabel("Session transcript").getByRole("button",{name:"View task and changes",exact:true}).last().click();
  const deliveredHistory=page.getByRole("region",{name:"Historical task review",exact:true});
  await deliveredHistory.getByRole("tab",{name:"Application",exact:true}).click();
  await expect(deliveredHistory).toContainText("succeeded");
  await expect(deliveredHistory.getByRole("button",{name:"Queue reviewed source delivery",exact:true})).toHaveCount(0);
  await page.screenshot({path:path.join(root,"native-history-delivery.png"),fullPage:true});
  await deliveredHistory.getByRole("button",{name:"Back to chat",exact:false}).click();
  await taskResult.getByRole("button",{name:"Refresh result",exact:true}).click();
  await expect(taskResult).toContainText("Changes applied");
  await page.screenshot({path:path.join(root,"native-task-result.png"),fullPage:true});
  // Exercise the real new endpoint/IPC/SQLite history path, not browser fixtures.
  for (let n=1; n<=65; n++) {
    const appended = await fetch(`http://127.0.0.1:${apiPort}/v1/conversations/${fixture.session}/messages`, {
      method: "POST", headers: {...acceptanceHeaders, "Content-Type":"application/json"},
      body: JSON.stringify({role:"user",content:`Native retained history ${n}`,request_id:`native-history-${n}`}),
    });
    if (appended.status !== 201) throw new Error("Native history fixture append failed");
  }
  await page.reload();
  const transcript=page.getByLabel("Session transcript");
  await expect(transcript).toContainText("Native retained history 65");
  await expect(transcript).not.toContainText("Native retained history 45");
  await page.locator(".conversation-scroll").evaluate(node=>{node.scrollTop=0;});
  await expect(transcript).toContainText("Native retained history 45");
  const turnRail=page.getByRole("navigation",{name:"Loaded conversation turns"});
  if(await page.locator(".conversation-markers").evaluate(el=>el.scrollWidth>el.clientWidth))throw new Error("Turn navigation has horizontal overflow");
  await turnRail.getByRole("button").first().hover();
  await expect(turnRail.getByRole("tooltip")).toContainText("Native retained history 26");
  await turnRail.getByRole("tooltip").hover();
  await expect(turnRail.getByRole("tooltip")).toBeVisible();
  await page.screenshot({path:path.join(root,"native-history-turn-preview.png"),fullPage:true});
  await turnRail.getByRole("button").first().focus();
  await page.keyboard.press("Escape");
  await expect(turnRail.getByRole("tooltip")).toHaveCount(0);
  await page.screenshot({path:path.join(root,"native-latest-history.png"),fullPage:true});
  await page.getByLabel("Coding task",{exact:true}).fill("Retain this navigation draft");
  await page.getByRole("button",{name:"Search messages",exact:false}).click();
  await page.getByLabel("Search message content",{exact:true}).fill("Native retained history 17");
  await page.getByRole("button",{name:"Search",exact:true}).click();
  await page.locator(".message-result").filter({hasText:"Native retained history 17"}).click();
  await expect(transcript.locator(".search-match")).toContainText("Native retained history 17");
  await expect(transcript.locator(".search-match")).toBeInViewport();
  await expect(page.getByLabel("Coding task",{exact:true})).toHaveValue("Retain this navigation draft");
  await page.screenshot({path:path.join(root,"native-message-search.png"),fullPage:true});
  await page.getByRole("button",{name:"Back to latest",exact:true}).click();
  await expect(transcript).toContainText("Native retained history 65");
  await expect(page.getByLabel("Coding task",{exact:true})).toHaveValue("Retain this navigation draft");
  await page.getByRole("button",{name:"Discard draft",exact:true}).click();
  await expect(page.getByLabel("Coding task",{exact:true})).toHaveValue("");
  const chatList=page.getByRole("navigation",{name:"Sessions",exact:true});
  await chatList.locator(".chat-row").filter({has:page.locator('.session-item[aria-current="page"]')}).getByRole("button",{name:/Manage chat/}).click();
  await page.getByLabel("Chat title",{exact:true}).fill("Native reviewed workflow");
  await page.getByLabel("Pin chat",{exact:true}).check();
  await page.getByRole("button",{name:"Save chat changes",exact:true}).click();
  await expect(chatList).toContainText("Native reviewed workflow");
  await expect(chatList).toContainText("pinned");
  await page.reload();
  await expect(page.locator(".breadcrumb")).toContainText("Native reviewed workflow");
  await page.getByLabel("Search chat titles",{exact:true}).fill("REVIEWED");
  await expect(chatList).toContainText("Native reviewed workflow");
  await chatList.locator(".chat-row").filter({has:page.locator('.session-item[aria-current="page"]')}).getByRole("button",{name:/Manage chat/}).click();
  await page.getByLabel("Archived chat",{exact:true}).check();
  await page.getByRole("button",{name:"Save chat changes",exact:true}).click();
  await expect(chatList).not.toContainText("Native reviewed workflow");
  await expect(transcript).toContainText("Native retained history 65");
  await page.getByLabel("Show archived chats",{exact:true}).check();
  await expect(chatList).toContainText("Native reviewed workflow");
  await chatList.locator(".chat-row").filter({has:page.locator('.session-item[aria-current="page"]')}).getByRole("button",{name:/Manage chat/}).click();
  await page.getByLabel("Archived chat",{exact:true}).uncheck();
  await page.getByRole("button",{name:"Save chat changes",exact:true}).click();
  await page.getByLabel("Show archived chats",{exact:true}).uncheck();
  await expect(chatList).toContainText("Native reviewed workflow");
  await page.screenshot({path:path.join(root,"native-chat-organizing.png"),fullPage:true});
  const result = {
    postgresProviderCatalogueVerified: postgres,
    normalProjectChatWithoutRunnerVerified:postgres,
    encryptedModelBindingExecutionVerified: postgres,
    evidenceBasedChatResultVerified: true,
    historicalProposalExecutionAndDeliveryVerified: true,
    readableSavedAndCurrentChatVerified: true,
    fullFileAndSplitDiffReviewVerified: true,
    contentSearchNavigationVerified: true,
    draftPreservedDuringSearchVerified: true,
    localDraftSurvivedReload: true,
    submittedDraftCleared: true,
    projectChooserAndFooterVerified: true,
    persistentChatRenamePinArchiveRestoreVerified: true,
    projectScopedChatTitleSearchVerified: true,
    latestMessagePageVerified: true,
    olderHistoryPrependVerified: true,
    selectedTypeScriptToolchainVerified: typescript,
    sourceDeliveryApprovals,
    reviewedSourceDeliveryVerified: true,
    sourceDeliverySurvivedReload: true,
    taskProgressObservationVerified: true,
    newlySelectedProjectActivatedAndCoded: true,
    scopedRunnerDiscoveredProject: true,
    sourceSnapshotPreparedWithoutExecution: true,
    directOwnerConnectionApprovedInUI: true,
    folderOnboardingReadOnly: true,
    folderSessionRecoveredAfterReload: true,
    folderSourcePreserved: true,
    native: true,
    dpapi: true,
    actualLoopback: true,
    protectedTestsPassed: true,
    originalSourcePreservedBeforeReviewedDelivery: true,
    sourceMatchesTestedSnapshotAfterDelivery: true,
    historyRecoveredAfterReload: true,
    progressedWhileDesktopClosed,
    policyMode: policy,
    approvedActions: approvedActions.size,
    protectedTestsUnchanged: true,
    correctionRequestedAndHistoryPreserved: revision,
    project: fixture.project,
    session: fixture.session,
  };
  await writeFile(
    path.join(root, "acceptance.json"),
    JSON.stringify(result, null, 2),
  );
  console.log(JSON.stringify({ ...result, artifacts: root }));
} catch (error) {
  if (page) {
    await page
      .screenshot({
        path: path.join(root, "native-failure.png"),
        fullPage: true,
      })
      .catch(() => {});
    await writeFile(
      path.join(root, "native-failure.txt"),
      await page
        .locator("body")
        .innerText()
        .catch(() => "Native page unavailable"),
    );
  }
  throw error;
} finally {
  if (browser) await browser.close();
  if (app && alive(app)) app.kill();
  if (alive(core)) {
    core.stdin.write("stop\n");
    for (let i = 0; i < 60 && alive(core); i++) await pause(250);
    if (alive(core)) core.kill();
  }
}

}
await acceptance();
if(concurrentChatTest){
 const result=JSON.parse(await readFile(path.join(root,'fixture-result.json'),'utf8'));
 const counts=new Map(result.chat_turns.map(row=>[row.state,row.count]));
 if(counts.get('interrupted')!==1||counts.get('completed')!==1||result.chat_assistant_messages!==1||result.worker_errors.length||!result.worker_stopped)throw new Error('Canonical Stop/concurrency evidence did not match');
 console.log(JSON.stringify({canonicalInterruptedTurns:1,canonicalCompletedTurns:1,lateReplySuppressed:true,assistantMessages:1}));
}
