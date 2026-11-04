import {highlightSource} from './syntaxEngine';
self.onmessage=(event:MessageEvent<{path:string;before:string;after:string}>)=>{
  const {path,before,after}=event.data;
  self.postMessage({before:highlightSource(path,before),after:highlightSource(path,after)});
};
