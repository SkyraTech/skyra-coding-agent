import type {DiffRow} from '../../../packages/client/src/proposal.ts';
export const rowIdentity=(row:DiffRow)=>`${row.kind}:${row.old??''}:${row.next??''}`;
/** Starts of rendered edit regions; hidden-context markers also separate regions. */
export function changeStarts(rows:(DiffRow|number)[]){
  const starts=new Map<string,number>();let editing=false;
  for(const row of rows){
    if(typeof row==='number'||row.kind==='same'){editing=false;continue;}
    if(!editing)starts.set(rowIdentity(row),starts.size);
    editing=true;
  }
  return starts;
}
