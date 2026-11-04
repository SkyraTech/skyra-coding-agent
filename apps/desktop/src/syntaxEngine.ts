import {createLowlight} from 'lowlight';
import javascript from 'highlight.js/lib/languages/javascript';
import typescript from 'highlight.js/lib/languages/typescript';
import json from 'highlight.js/lib/languages/json';
import css from 'highlight.js/lib/languages/css';
import xml from 'highlight.js/lib/languages/xml';
import python from 'highlight.js/lib/languages/python';
import csharp from 'highlight.js/lib/languages/csharp';
import rust from 'highlight.js/lib/languages/rust';
import bash from 'highlight.js/lib/languages/bash';
import markdown from 'highlight.js/lib/languages/markdown';
import yaml from 'highlight.js/lib/languages/yaml';
import sql from 'highlight.js/lib/languages/sql';
import go from 'highlight.js/lib/languages/go';
import java from 'highlight.js/lib/languages/java';
import cpp from 'highlight.js/lib/languages/cpp';
import {sourceLanguage,canHighlight,syntaxLimits,type HighlightedSource,type SyntaxToken} from './syntaxTokens.ts';
const highlighter=createLowlight({xml,javascript,typescript,json,css,python,csharp,rust,bash,markdown,yaml,sql,go,java,cpp});
type Node={type:string;value?:string;properties?:{className?:unknown};children?:Node[]};
/** Grammar output is converted to text + bounded classes, never serialized HTML. */
export function highlightSource(path:string,value:string):HighlightedSource|null{
  const language=sourceLanguage(path);if(!language||!canHighlight(value))return null;
  try{
    const tree=highlighter.highlight(language,value),flat:SyntaxToken[]=[];
    let visited=0;
    const visit=(node:Node,inherited:string,depth:number)=>{
      if(++visited>syntaxLimits.tokens||depth>syntaxLimits.depth)throw new Error('Token budget');
      const raw=node.properties?.className;
      const own=Array.isArray(raw)?raw.filter((v):v is string=>typeof v==='string'&&/^(hljs-[a-z0-9_-]+|[a-z0-9_-]+)$/.test(v)).slice(0,6).join(' '):'';
      const className=[...new Set(`${inherited} ${own}`.split(' ').filter(Boolean))].slice(0,12).join(' ');
      if(node.type==='text'&&typeof node.value==='string')flat.push({text:node.value,className});
      else for(const child of node.children||[])visit(child,className,depth+1);
    };
    visit(tree,'',0);
    if(flat.map(token=>token.text).join('')!==value)return null;
    const lines:SyntaxToken[][]=[[]];let count=0;
    for(const token of flat){
      const parts=token.text.split(/(?<=\n)/);
      for(const part of parts){if(!part)continue;if(++count>syntaxLimits.tokens)return null;lines.at(-1)!.push({text:part,className:token.className});if(part.endsWith('\n'))lines.push([]);}
    }
    return {language,lines};
  }catch{return null;}
}
