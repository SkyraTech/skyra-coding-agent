"""Bounded YAML node evidence, without constructors, aliases or executable tags."""
import hashlib
from pathlib import Path
import yaml
from .readers import FileReadError,decode_text,redact

PREFIX='tag:yaml.org,2002:'
TAGS={PREFIX+name for name in ('str','bool','int','float','null','timestamp','seq','map')}


def selection(value):
    if type(value) is not dict or set(value)-{'document','path'}:raise FileReadError('Invalid YAML selection')
    result={'document':1,'path':[],**value};path=result['path']
    if type(result['document']) is not int or not 1<=result['document']<=20:raise FileReadError('Invalid YAML document')
    if type(path) is not list or len(path)>32 or any(not (type(part) is int and 0<=part<=20000 or type(part) is str and len(part)<=128 and not any(ord(c)<32 for c in part)) for part in path):raise FileReadError('Invalid YAML path')
    result['path']=list(path)
    return result


def _parse(data):
    if type(data) is not bytes or not 0<len(data)<=1048576:raise FileReadError('Invalid YAML byte size')
    text,_=decode_text(data);depth=0;nodes=0;documents=0
    try:
        for event in yaml.parse(text,Loader=yaml.SafeLoader):
            if isinstance(event,yaml.events.AliasEvent) or getattr(event,'anchor',None) is not None:raise FileReadError('YAML aliases and anchors are unsupported')
            tag=getattr(event,'tag',None)
            if tag is not None and tag not in TAGS:raise FileReadError('Unsupported YAML tag')
            if isinstance(event,yaml.events.DocumentStartEvent):
                documents+=1
                if documents>20:raise FileReadError('YAML document limit exceeded')
            if isinstance(event,(yaml.events.MappingStartEvent,yaml.events.SequenceStartEvent)):
                depth+=1
                if depth>64:raise FileReadError('YAML depth exceeded')
            elif isinstance(event,(yaml.events.MappingEndEvent,yaml.events.SequenceEndEvent)):depth-=1
            if isinstance(event,(yaml.events.MappingStartEvent,yaml.events.SequenceStartEvent,yaml.events.ScalarEvent)):
                nodes+=1
                if nodes>20000:raise FileReadError('YAML node limit exceeded')
        roots=list(yaml.compose_all(text,Loader=yaml.SafeLoader))
        pending=list(roots)
        while pending:
            node=pending.pop()
            if node.tag not in TAGS or (isinstance(node,yaml.ScalarNode) and node.tag in {PREFIX+'seq',PREFIX+'map'}) or (isinstance(node,yaml.SequenceNode) and node.tag!=PREFIX+'seq') or (isinstance(node,yaml.MappingNode) and node.tag!=PREFIX+'map'):raise FileReadError('Unsupported YAML node')
            if isinstance(node,yaml.MappingNode):
                keys=set()
                for key,child in node.value:
                    if not isinstance(key,yaml.ScalarNode) or key.tag!=PREFIX+'str' or key.value in keys:raise FileReadError('YAML mapping keys must be unique strings')
                    keys.add(key.value);pending.append(child)
            elif isinstance(node,yaml.SequenceNode):pending.extend(node.value)
        return roots
    except yaml.YAMLError:raise FileReadError('YAML could not be parsed safely') from None


def _sensitive(key):return redact(key+':')=='[redacted sensitive line]'


def _evidence(data,name,yaml_selection):
    scope=selection(yaml_selection)
    if Path(name).suffix.lower() not in {'.yaml','.yml'}:raise FileReadError('YAML selector requires a YAML file')
    roots=_parse(data);found=scope['document']<=len(roots);protected=False
    node=roots[scope['document']-1] if found else None
    for part in scope['path']:
        if not found or protected:break
        if isinstance(node,yaml.MappingNode) and type(part) is str:
            if _sensitive(part):protected=True;break
            child=next((child for key,child in node.value if key.value==part),None)
        elif isinstance(node,yaml.SequenceNode) and type(part) is int:child=node.value[part] if part<len(node.value) else None
        else:child=None
        if child is None:found=False
        else:node=child
    units=[];limited=False
    if found and not protected:
        pending=[(node,scope['path'])]
        while pending:
            current,path=pending.pop()
            if len(units)>=500:limited=True;break
            location='YAML document '+str(scope['document'])+' /'+'/'.join(str(part).replace('~','~0').replace('/','~1') for part in path)
            if isinstance(current,yaml.MappingNode) and current.value:
                for key,child in reversed(current.value):
                    if _sensitive(key.value):
                        child=yaml.ScalarNode(PREFIX+'str','[redacted sensitive line]')
                    pending.append((child,path+[key.value]))
                continue
            if isinstance(current,yaml.SequenceNode) and current.value:
                pending.extend((child,path+[index]) for index,child in reversed(list(enumerate(current.value))));continue
            raw=current.value if isinstance(current,yaml.ScalarNode) else ('{}' if isinstance(current,yaml.MappingNode) else '[]')
            if any(type(part) is str and _sensitive(part) for part in path):raw='[redacted sensitive line]'
            if len(raw)>360 or len(location)>360:limited=True
            units.append({'locator':redact(location),'text':redact(raw),'scalar_tag':current.tag[len(PREFIX):],
                          'source_line':current.start_mark.line+1 if current.start_mark else None})
    metadata={**scope,'path':[redact(part) if type(part) is str else part for part in scope['path']],
              'total_documents':len(roots),'found':found and not protected,'protected':protected,
              'selection_complete':found and not protected and not limited}
    warnings=['YAML scalar spelling/tags are preserved without constructing runtime objects. Mapping keys must be unique strings.',
              'Only the selected document/subtree is evidence. Aliases, anchors, merges, custom tags and binary values are unsupported.']
    if protected:warnings.append('Sensitive ancestor path is protected; descendant values are unavailable.')
    elif not found:warnings.append('Requested document/path is missing; no other subtree was returned.')
    return units,metadata,warnings,limited


def read(data,name,*,yaml_selection,start_line=1,max_lines=16):
    if type(start_line) is not int or start_line<1 or type(max_lines) is not int or not 1<=max_lines<=16:raise FileReadError('Invalid YAML evidence range')
    units,scope,warnings,limited=_evidence(data,name,yaml_selection)
    rows=[{'extracted_line':start_line+i,**unit} for i,unit in enumerate(units[start_line-1:start_line-1+max_lines])]
    return {'path':name,'sha256':hashlib.sha256(data).hexdigest(),'format':'yaml',
            'line_basis':'extracted units, not original source lines','yaml_selection':scope,'total_lines':len(units),
            'start_line':start_line if rows else None,'end_line':start_line+len(rows)-1 if rows else None,
            'units':rows,'content':'\n'.join(row['locator']+': '+row['text'] for row in rows),'warnings':warnings,
            'truncated':limited or bool(scope['path']) or scope['total_documents']>1 or start_line>1 or start_line-1+max_lines<len(units)}


def search(data,name,query,*,yaml_selection,max_matches=12):
    if not isinstance(query,str) or not query.strip() or len(query)>256 or type(max_matches) is not int or not 1<=max_matches<=100:raise FileReadError('Invalid YAML search')
    units,scope,warnings,limited=_evidence(data,name,yaml_selection);matches=[];digest=hashlib.sha256(data).hexdigest()
    for number,unit in enumerate(units,1):
        if '[redacted sensitive line]' in (unit['text'],unit['locator']) or query.casefold() not in unit['text'].casefold():continue
        if len(matches)>=max_matches:limited=True;break
        matches.append({'path':name,'sha256':digest,'extracted_line':number,**unit})
    return {'path':name,'sha256':digest,'format':'yaml','line_basis':'extracted units, not original source lines',
            'yaml_selection':scope,'matches':matches,'warnings':warnings,'truncated':limited or bool(scope['path']) or scope['total_documents']>1,
            'coverage':'bounded selected YAML document/subtree','units_available':len(units)}
