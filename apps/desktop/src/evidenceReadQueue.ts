/** Background history reads must not flood the local service or delay current-task controls. */
export class EvidenceReadQueue {
  private active=0;
  private pending:Array<()=>void>=[];
  private concurrency:number;
  private capacity:number;
  constructor(concurrency=2,capacity=64){
    if(!Number.isInteger(concurrency)||concurrency<1||concurrency>8||!Number.isInteger(capacity)||capacity<1||capacity>256)throw new Error('Invalid evidence queue bounds.');
    this.concurrency=concurrency;this.capacity=capacity;
  }
  private pump(){while(this.active<this.concurrency&&this.pending.length)this.pending.shift()!();}
  run<T>(read:()=>Promise<T>,signal:AbortSignal):Promise<T>{
    return new Promise((resolve,reject)=>{
      if(signal.aborted){reject(new Error('Saved result read cancelled.'));return;}
      if(this.pending.length>=this.capacity){reject(new Error('Saved result reads are busy. Refresh this result later.'));return;}
      const cancel=()=>{
        const index=this.pending.indexOf(start);
        if(index<0)return;
        this.pending.splice(index,1);signal.removeEventListener('abort',cancel);
        reject(new Error('Saved result read cancelled.'));
      };
      const start=()=>{
        signal.removeEventListener('abort',cancel);
        if(signal.aborted){reject(new Error('Saved result read cancelled.'));return;}
        this.active++;
        Promise.resolve().then(read).then(resolve,reject).finally(()=>{this.active--;this.pump();});
      };
      this.pending.push(start);signal.addEventListener('abort',cancel,{once:true});this.pump();
    });
  }
}
export const savedEvidenceReads=new EvidenceReadQueue();
