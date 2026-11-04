import {test} from 'node:test';
import assert from 'node:assert/strict';
import {messagePage} from '../packages/client/src/catalog.ts';

test('message page validates ordered unique IDs and bound exclusive cursor',()=>{
  const row=id=>({id,role:'user',content:'Retained message'});
  assert.deepEqual(messagePage({messages:[row(7),row(9)],has_more:true,next_before:7}),{messages:[row(7),row(9)],more:true,before:7});
  for(const raw of [
    {messages:[row(9),row(7)],has_more:true,next_before:9},
    {messages:[row(7),row(7)],has_more:true,next_before:7},
    {messages:[row(7)],has_more:true,next_before:8},
    {messages:[],has_more:true,next_before:0},
    {messages:[],has_more:false,next_before:7},
    {messages:[row(0)],has_more:false,next_before:0},
    {messages:[],has_more:'false',next_before:0},
  ]) assert.throws(()=>messagePage(raw));
});
