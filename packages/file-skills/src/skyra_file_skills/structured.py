"""Bounded JSON Pointer evidence; no expressions, execution or remote resolution."""
import hashlib
import json
import math
import re
from pathlib import Path
from .readers import FileReadError, decode_text, redact


def pointer(value):
    if not isinstance(value,str) or len(value)>256 or (value and not value.startswith('/')) or any(ord(c)<32 for c in value):
        raise FileReadError('Invalid JSON pointer')
    if re.search(r'~(?![01])',value):raise FileReadError('Invalid JSON pointer escape')
    return [part.replace('~1','/').replace('~0','~') for part in value[1:].split('/')] if value else []


def _pairs(items):
    result={}
    for key,value in items:
        if key in result:raise FileReadError('Duplicate JSON keys are ambiguous')
        result[key]=value
    return result


def _parse(data):
    if type(data) is not bytes or not 0<len(data)<=1_048_576:raise FileReadError('Invalid JSON byte size')
    text,_=decode_text(data)
    # Bound nesting before invoking the parser, including arrays inside objects.
    depth=0;quoted=False;escaped=False
    for char in text:
        if quoted:
            if escaped:escaped=False
            elif char=='\\':escaped=True
            elif char=='"':quoted=False
        elif char=='"':quoted=True
        elif char in '[{':
            depth+=1
            if depth>64:raise FileReadError('JSON nesting exceeds limit')
        elif char in ']}':depth-=1
    def constant(_):raise FileReadError('Non-finite JSON number')
    try:value=json.loads(text,object_pairs_hook=_pairs,parse_constant=constant)
    except (ValueError,RecursionError,OverflowError):raise FileReadError('JSON could not be parsed safely') from None
    pending=[value];count=0
    while pending:
        current=pending.pop();count+=1
        if count>20000:raise FileReadError('JSON node limit exceeded')
        if isinstance(current,dict):pending.extend(current.values())
        elif isinstance(current,list):pending.extend(current)
        elif isinstance(current,float) and not math.isfinite(current):raise FileReadError('Non-finite JSON number')
    return value


def _evidence(data,name,json_pointer):
    parts=pointer(json_pointer)
    if Path(name).suffix.lower()!='.json':raise FileReadError('JSON selector requires a JSON file')
    value=_parse(data);found=True;blocked=False
    for part in parts:
        if redact(part+':')=='[redacted sensitive line]':blocked=True;break
        if isinstance(value,dict) and part in value:value=value[part]
        elif isinstance(value,list) and re.fullmatch(r'0|[1-9][0-9]*',part) and len(part)<9 and int(part)<len(value):value=value[int(part)]
        else:found=False;break
    units=[];limited=False
    if found and not blocked:
        pending=[(json_pointer,value)]
        while pending:
            location,current=pending.pop()
            if len(units)>=500:limited=True;break
            if isinstance(current,dict) and current:
                # Replace sensitive subtrees as a unit; descendant values are unavailable.
                for key,child in reversed(list(current.items())):
                    child_path=location+'/'+key.replace('~','~0').replace('/','~1')
                    if redact(key+':')=='[redacted sensitive line]':
                        pending.append((child_path,'[redacted sensitive line]'))
                    else:pending.append((child_path,child))
                continue
            if isinstance(current,list) and current:
                pending.extend((location+'/'+str(index),current[index]) for index in range(len(current)-1,-1,-1));continue
            raw=json.dumps(current,ensure_ascii=False,allow_nan=False)
            loc=redact(location or '(root)');text=redact(raw)
            if len(location)>360 or len(raw)>360:limited=True
            if loc=='[redacted sensitive line]':text='[redacted sensitive line]'
            units.append({'locator':loc,'text':text})
    warnings=['JSON pointer evidence, not original source lines. Only the selected subtree is covered; redacted values are unavailable.']
    if not found:warnings.append('Requested JSON pointer is missing; no other subtree was read.')
    if blocked:warnings.append('Requested JSON subtree is protected; no descendant values were read.')
    return units,{'pointer':redact(json_pointer),'found':found and not blocked,'protected':blocked,'selection_complete':not limited and found and not blocked},warnings,limited


def read(data,name,*,json_pointer,start_line=1,max_lines=16):
    if type(start_line) is not int or start_line<1 or type(max_lines) is not int or not 1<=max_lines<=16:raise FileReadError('Invalid JSON evidence range')
    units,scope,warnings,limited=_evidence(data,name,json_pointer)
    rows=[{'extracted_line':start_line+i,**unit} for i,unit in enumerate(units[start_line-1:start_line-1+max_lines])]
    return {'path':name,'sha256':hashlib.sha256(data).hexdigest(),'format':'json',
            'line_basis':'extracted units, not original source lines','json_selection':scope,
            'total_lines':len(units),'start_line':start_line if rows else None,'end_line':start_line+len(rows)-1 if rows else None,
            'units':rows,'content':'\n'.join(row['locator']+': '+row['text'] for row in rows),'warnings':warnings,
            'truncated':limited or bool(json_pointer) or start_line>1 or start_line-1+max_lines<len(units)}


def search(data,name,query,*,json_pointer,max_matches=12):
    if not isinstance(query,str) or not query.strip() or len(query)>256 or type(max_matches) is not int or not 1<=max_matches<=100:raise FileReadError('Invalid JSON search')
    units,scope,warnings,limited=_evidence(data,name,json_pointer);matches=[];digest=hashlib.sha256(data).hexdigest()
    for number,unit in enumerate(units,1):
        if '[redacted sensitive line]' in (unit['text'],unit['locator']) or query.casefold() not in unit['text'].casefold():continue
        if len(matches)>=max_matches:limited=True;break
        matches.append({'path':name,'sha256':digest,'extracted_line':number,**unit})
    return {'path':name,'sha256':digest,'format':'json','line_basis':'extracted units, not original source lines',
            'json_selection':scope,'matches':matches,'warnings':warnings,'truncated':limited or bool(json_pointer),
            'coverage':'bounded selected JSON subtree','units_available':len(units)}
