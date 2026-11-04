/** Local AST security checks; no source/model uploads, remote configs or auto-fixes. */
import {createRequire} from 'node:module';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const require=createRequire(path.join(root,'.runtime/js-security-tools/package.json'));
const expected=JSON.parse(await readFile(path.join(root,'tools/js-security/package.json'),'utf8')).dependencies;
for(const [name,version] of Object.entries(expected)){
  if(require(name+'/package.json').version!==version)throw new Error('Security tool version mismatch: '+name);
}
const {ESLint}=require('eslint'),parser=require('@typescript-eslint/parser');
const security=require('eslint-plugin-security'),dom=require('eslint-plugin-no-unsanitized');
const eslint=new ESLint({cwd:root,overrideConfigFile:true,overrideConfig:[{
  files:['apps/desktop/src/**/*.{ts,tsx}','packages/client/src/**/*.{ts,tsx}'],
  ignores:['apps/desktop/src/fixture.ts'],
  languageOptions:{parser,ecmaVersion:'latest',sourceType:'module',parserOptions:{ecmaFeatures:{jsx:true}}},
  plugins:{security,'no-unsanitized':dom},
  rules:{...security.configs.recommended.rules,'no-unsanitized/property':'error',
    'no-unsanitized/method':'error','no-eval':'error','no-new-func':'error',
    'no-implied-eval':'error','no-script-url':'error','no-unsafe-finally':'error'},
}]});
const probes=[
  {code:'element.innerHTML = untrusted;',expected:'no-unsanitized/property'},
  {code:'eval(untrusted);',expected:'no-eval'},
  {code:'element.textContent = "safe plain text";',expected:null},
];
for(const probe of probes){
  const [result]=await eslint.lintText(probe.code,{filePath:'apps/desktop/src/__security_probe.ts'});
  if(probe.expected?!result.messages.some(message=>message.ruleId===probe.expected):result.errorCount>0)throw new Error('Security rule self-test failed');
}
const results=await eslint.lintFiles(['apps/desktop/src/**/*.{ts,tsx}','packages/client/src/**/*.{ts,tsx}']);
const findings=results.filter(result=>result.messages.length).map(result=>({
  file:path.relative(root,result.filePath).replaceAll('\\','/'),
  messages:result.messages.map(({ruleId,severity,line,column,fatal})=>({ruleId,severity,line,column,fatal:!!fatal})),
}));
const summary={self_test:'passed',time_utc:new Date().toISOString(),tools:expected,files:results.length,
  errors:results.reduce((sum,result)=>sum+result.errorCount,0),
  warnings:results.reduce((sum,result)=>sum+result.warningCount,0),
  parse_errors:results.reduce((sum,result)=>sum+result.fatalErrorCount,0),
  scope:'local non-type-aware AST checks on desktop/client production TypeScript; fixture excluded',
  not_covered:['data-flow/taint proof','native IPC implementation','dependencies','penetration testing']};
summary.status=summary.parse_errors?'incomplete':summary.errors||summary.warnings?'needs_review':'no_findings';
await mkdir(path.join(root,'.runtime/security'),{recursive:true});
await writeFile(path.join(root,'.runtime/security/javascript-static.json'),JSON.stringify({summary,findings},null,2));
console.log(JSON.stringify(summary));
process.exitCode=summary.parse_errors?2:summary.errors||summary.warnings?1:0;
