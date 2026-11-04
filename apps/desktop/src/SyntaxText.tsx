import type {SyntaxToken} from './syntaxTokens';
export default function SyntaxText({tokens,text}:{tokens?:SyntaxToken[];text:string}){
  if(!tokens||tokens.map(token=>token.text).join('')!==text)return <>{text}</>;
  return <>{tokens.map((token,index)=>token.className?<span key={index} className={token.className}>{token.text}</span>:token.text)}</>;
}
