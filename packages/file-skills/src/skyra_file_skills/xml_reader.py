"""Bounded XML tree evidence. No XPath, DTDs, entities, XInclude or network."""
import hashlib
import io
from pathlib import Path
from defusedxml import ElementTree as SafeTree
from defusedxml.common import DefusedXmlException
from .readers import FileReadError, redact


def selection(value):
    if type(value) is not list or len(value)>32 or any(type(index) is not int or not 1<=index<=20000 for index in value):
        raise FileReadError('Invalid XML child path')
    return list(value)


def _local(name):return name.rsplit('}',1)[-1]


def _sensitive(name):return redact(_local(name)+':')=='[redacted sensitive line]'


def _protected(node):
    return _sensitive(node.tag) or any(_sensitive(key) or
        (_local(key).casefold() in {'name','key','id'} and _sensitive(value)) for key,value in node.attrib.items())


def _parse(data):
    if type(data) is not bytes or not 0<len(data)<=1048576:raise FileReadError('Invalid XML byte size')
    depth=0;nodes=0
    try:
        parser=SafeTree.iterparse(io.BytesIO(data),events=('start','end'),forbid_dtd=True,forbid_entities=True,forbid_external=True)
        for event,node in parser:
            if event=='start':
                depth+=1;nodes+=1
                if depth>64 or nodes>20000 or len(node.attrib)>100:raise FileReadError('XML tree exceeds limits')
            else:depth-=1
        return parser.root
    except (SafeTree.ParseError,DefusedXmlException,ValueError,RecursionError):
        raise FileReadError('XML could not be parsed safely') from None


def _evidence(data,name,xml_path):
    path=selection(xml_path)
    if Path(name).suffix.lower()!='.xml':raise FileReadError('XML selector requires an XML file')
    root=_parse(data);node=root;found=True;blocked=_protected(root)
    for index in path:
        if blocked:break
        if index>len(node):found=False;break
        node=node[index-1];blocked=_protected(node)
    units=[];limited=False;children=[]
    def emit(location,text):
        nonlocal limited
        if len(units)>=500:limited=True;return
        if len(location)>360 or len(text)>360:limited=True
        units.append({'locator':redact(location),'text':redact(text)})
    if found and not blocked:
        children=[{'path':path+[i],'tag':redact(child.tag)} for i,child in enumerate(node,1) if i<=20]
        pending=[(node,path,None)]
        while pending:
            current,current_path,tail=pending.pop()
            prefix='XML '+('/'+('/'.join(map(str,current_path))) if current_path else '/')+' '+current.tag
            if tail is not None:
                emit(prefix+f' tail after child {tail[0]}',tail[1]);continue
            if _protected(current):emit(prefix,'[redacted sensitive line]');continue
            for key,value in current.attrib.items():emit(prefix+' @'+key,value)
            if current.text is not None and current.text.strip():emit(prefix+' text',current.text)
            elif len(current)==0 and not current.attrib:emit(prefix+' text','')
            for index,child in reversed(list(enumerate(current,1))):
                # Tail text belongs to the selected parent, not the child subtree.
                if child.tail is not None and child.tail.strip():pending.append((current,current_path,(index,child.tail)))
                pending.append((child,current_path+[index],None))
            if len(units)>=500:
                limited=limited or bool(pending);break
    scope={'path':path,'found':found and not blocked,'protected':blocked,
           'root_tag':redact(root.tag),'selected_tag':redact(node.tag) if found and not blocked else None,
           'children':children,'children_truncated':found and not blocked and len(node)>20,
           'selection_complete':found and not blocked and not limited}
    warnings=['XML child paths use 1-based element positions, not XPath or source lines. Namespace-qualified names are preserved.',
              'Only the selected subtree is evidence. Comments/processing instructions are omitted. DTDs/entities are rejected; XInclude and schemas are not resolved.']
    if blocked:warnings.append('Selected element or ancestor is protected; descendant values are unavailable.')
    elif not found:warnings.append('Requested child path is missing; no other subtree was returned.')
    return units,scope,warnings,limited


def read(data,name,*,xml_path,start_line=1,max_lines=16):
    if type(start_line) is not int or start_line<1 or type(max_lines) is not int or not 1<=max_lines<=16:raise FileReadError('Invalid XML evidence range')
    units,scope,warnings,limited=_evidence(data,name,xml_path)
    rows=[{'extracted_line':start_line+i,**unit} for i,unit in enumerate(units[start_line-1:start_line-1+max_lines])]
    return {'path':name,'sha256':hashlib.sha256(data).hexdigest(),'format':'xml',
            'line_basis':'extracted units, not original source lines','xml_selection':scope,'total_lines':len(units),
            'start_line':start_line if rows else None,'end_line':start_line+len(rows)-1 if rows else None,
            'units':rows,'content':'\n'.join(row['locator']+': '+row['text'] for row in rows),'warnings':warnings,
            'truncated':limited or bool(xml_path) or start_line>1 or start_line-1+max_lines<len(units)}


def search(data,name,query,*,xml_path,max_matches=12):
    if not isinstance(query,str) or not query.strip() or len(query)>256 or type(max_matches) is not int or not 1<=max_matches<=100:raise FileReadError('Invalid XML search')
    units,scope,warnings,limited=_evidence(data,name,xml_path);matches=[];digest=hashlib.sha256(data).hexdigest()
    for number,unit in enumerate(units,1):
        if '[redacted sensitive line]' in (unit['text'],unit['locator']) or query.casefold() not in unit['text'].casefold():continue
        if len(matches)>=max_matches:limited=True;break
        matches.append({'path':name,'sha256':digest,'extracted_line':number,**unit})
    return {'path':name,'sha256':digest,'format':'xml','line_basis':'extracted units, not original source lines',
            'xml_selection':scope,'matches':matches,'warnings':warnings,'truncated':limited or bool(xml_path),
            'coverage':'bounded selected XML subtree','units_available':len(units)}
