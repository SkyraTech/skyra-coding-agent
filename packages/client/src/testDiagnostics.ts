/** Strict projection: no free-form diagnostic messages or process output. */
export type TestDiagnostics={origin:'untrusted_test_output';coverage:'bounded';available:boolean;limited:boolean;categories:string[];locations:{path:string;line:number;code?:string}[]};
const categories=new Set(['assertion','syntax','import','compiler','timeout','output_limit','cleanup_unconfirmed','cancelled','deadline','process_failure']);
function object(value:unknown):Record<string,unknown>{if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Invalid test diagnostics.');return value as Record<string,unknown>;}
export function checkedDiagnostics(value:unknown):TestDiagnostics{
 const d=object(value);
 if(d.origin!=='untrusted_test_output'||d.coverage!=='bounded'||typeof d.available!=='boolean'||typeof d.limited!=='boolean'||!Array.isArray(d.categories)||d.categories.length>10||!d.categories.every(c=>typeof c==='string'&&categories.has(c))||new Set(d.categories).size!==d.categories.length||!Array.isArray(d.locations)||d.locations.length>8)throw new Error('Invalid bounded diagnostics.');
 const locations=d.locations.map(raw=>{
  const p=object(raw);
  if(typeof p.path!=='string'||!p.path||p.path.length>512||/[\\:\u0000-\u001f\u007f]/.test(p.path)||p.path.split('/').some(part=>!part||part==='.'||part==='..')||typeof p.line!=='number'||!Number.isSafeInteger(p.line)||p.line<1||p.line>1000000||p.code!==undefined&&(typeof p.code!=='string'||! /^(TS|CS)[0-9]{3,5}$/.test(p.code)||p.code.length>7||p.code.trim()!==p.code))throw new Error('Invalid reported source location.');
  return {path:p.path,line:p.line,...(p.code===undefined?{}:{code:p.code as string})};
 });
 if(!d.available&&(locations.length||d.categories.length||d.limited))throw new Error('Unconfirmed diagnostics cannot contain evidence.');
 return {origin:'untrusted_test_output',coverage:'bounded',available:d.available,limited:d.limited,categories:d.categories as string[],locations};
}
