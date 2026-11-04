import {test} from 'node:test';
import assert from 'node:assert/strict';
import {highlightSource} from '../apps/desktop/src/syntaxEngine.ts';
import {displayLine,sourceLanguage,syntaxLimits} from '../apps/desktop/src/syntaxTokens.ts';
const text=result=>result?.lines.flat().map(token=>token.text).join('');
test('syntax grammars preserve exact source, multiline state, Unicode and line endings',()=>{
  for(const [path,value] of [
    ['main.ts','/* first\nsecond */\r\nexport const value = "שלום 👋";\r\n'],
    ['main.py','def run():\n    return "hello"\n'],['main.cs','public class Example { public int Value = 42; }'],
    ['main.rs','fn main() { println!("hello"); }'],['main.sql','SELECT name FROM projects WHERE id = 1;'],
    ['main.json','{"ok": true}'],['main.css','body { color: red; }'],['main.yaml','name: skyra\n'],
    ['main.go','package main\nfunc main() {}'],['main.java','public class Test {}'],['main.cpp','int main() { return 0; }'],
    ['main.sh','echo "hello"'],['main.md','# Hello\n**World**'],['main.html','<div title="hello">&lt;hello&gt;</div>'],
    ['main.js','const answer = 42;\n']
  ]){const result=highlightSource(path,value);assert.ok(result,path);assert.equal(text(result),value,path);}
  const multi=highlightSource('main.ts','/* first\nsecond */\nexport const value = 42;');
  assert.ok(multi.lines[1].some(token=>token.className.includes('comment')));
});
test('unsupported and over-budget inputs use plain text without language guessing',()=>{
  assert.equal(sourceLanguage('folder/FILE.TSX'),'typescript');
  for(const path of ['notes.txt','unknown','assets/image.png'])assert.equal(highlightSource(path,'const value = 42;'),null);
  assert.equal(highlightSource('main.ts','x'.repeat(syntaxLimits.characters+1)),null);
  assert.equal(highlightSource('main.ts','\n'.repeat(syntaxLimits.lines)),null);
});
test('hostile markup remains literal token text and line display preserves the source',()=>{
  const value='<img src=x onerror="window.reviewExecuted=1"><script>alert(1)</script>\r\n';
  const result=highlightSource('main.html',value);assert.equal(text(result),value);
  assert.ok(result.lines.flat().every(token=>/^[a-zA-Z0-9 _-]*$/.test(token.className)));
  assert.equal(displayLine(result.lines[0]).map(token=>token.text).join(''),value.slice(0,-2));
  const tokens=[{text:'a\r',className:'x'},{text:'\n',className:''}];
  assert.deepEqual(displayLine(tokens),[{text:'a',className:'x'}]);
  assert.equal(tokens[0].text,'a\r');
});
