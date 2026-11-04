export type SyntaxToken={text:string;className:string};
export type HighlightedSource={language:string;lines:SyntaxToken[][]};
export const syntaxLimits={characters:100_000,lines:4000,tokens:40_000,depth:64};
const languages:Record<string,string>={ts:'typescript',tsx:'typescript',js:'javascript',jsx:'javascript',mjs:'javascript',cjs:'javascript',json:'json',css:'css',html:'xml',htm:'xml',xml:'xml',svg:'xml',py:'python',cs:'csharp',rs:'rust',sh:'bash',bash:'bash',md:'markdown',yaml:'yaml',yml:'yaml',sql:'sql',go:'go',java:'java',c:'cpp',h:'cpp',cpp:'cpp',hpp:'cpp'};
export function sourceLanguage(path:string){return languages[path.split('/').at(-1)?.split('.').at(-1)?.toLowerCase()||'']||null;}
export function canHighlight(value:string){return value.length<=syntaxLimits.characters&&(value.match(/\n/g)?.length||0)<syntaxLimits.lines;}
// Remove only the displayed line ending. Full-file views retain the original tokens.
export function displayLine(tokens:SyntaxToken[]){
  const result=tokens.map(token=>({...token}));
  let remove=result.map(token=>token.text).join('').endsWith('\r\n')?2:result.map(token=>token.text).join('').endsWith('\n')?1:0;
  while(remove&&result.length){const token=result.at(-1)!;const count=Math.min(remove,token.text.length);token.text=token.text.slice(0,token.text.length-count);remove-=count;if(!token.text)result.pop();}
  return result;
}
