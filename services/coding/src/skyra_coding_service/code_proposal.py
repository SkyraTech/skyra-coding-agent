"""Read-only exact-text change proposals using the shared file boundary."""
import hashlib
import re
from .canonical import encode
from skyra_file_skills import FileReadError
from skyra_file_skills.readers import redact,safe_name
from pathlib import PurePosixPath

SCHEMA={'type':'object','additionalProperties':False,'properties':{
    'expected_sha256':{'type':'string','pattern':'^[a-f0-9]{64}$'},
    'before':{'type':'string','minLength':1,'maxLength':4000},
    'after':{'type':'string','maxLength':4000}},'required':['expected_sha256','before','after']}


def validate(value):
    if not isinstance(value,dict) or set(value)!=set(SCHEMA['required']):raise ValueError('Invalid change proposal')
    if not isinstance(value['expected_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',value['expected_sha256']):raise ValueError('Invalid source hash')
    for name in ['before','after']:
        text=value[name]
        if not isinstance(text,str) or len(text)>4000 or '\r' in text or '\0' in text or any(redact(line)!=line for line in text.splitlines()):raise ValueError('Unsupported or sensitive change text')
    if not value['before'] or value['before']==value['after'] or len(encode(value).encode())>10000:raise ValueError('Empty or oversized change proposal')
    return value


def prepare(source,data,path,value,results):
    value=validate(value)
    if not isinstance(path,str) or not safe_name(PurePosixPath(path).name):raise FileReadError('Unsupported source file')
    observed=any(row.get('action')=='read' and row.get('path')==path
        and row['result'].get('sha256')==value['expected_sha256']
        and isinstance(row['result'].get('content'),str) and value['before'] in row['result']['content']
        and not row['result'].get('error') for row in results)
    if not observed:raise FileReadError('Read the exact source range before proposing a change')
    original=source.read_bytes(path)
    if hashlib.sha256(original).hexdigest()!=value['expected_sha256']:raise FileReadError('Source changed')
    try:text=original.decode('utf-8')
    except UnicodeError:raise FileReadError('Only UTF-8 source proposals are supported') from None
    if '\0' in text or '\r' in text.replace('\r\n','') or ('\r\n' in text and '\n' in text.replace('\r\n','')):raise FileReadError('Unsupported line endings')
    newline='\r\n' if '\r\n' in text else '\n'
    before=value['before'].replace('\n',newline);after=value['after'].replace('\n',newline)
    if text.count(before)!=1:raise FileReadError('Source match must be unique')
    proposed=text.replace(before,after,1).encode('utf-8')
    if len(proposed)>source.max_file_bytes:raise FileReadError('Proposed file exceeds limit')
    identity={'turn_id':data['id'],'path':path,'source_sha256':value['expected_sha256'],
              'proposed_sha256':hashlib.sha256(proposed).hexdigest(),'before':value['before'],'after':value['after']}
    return {'proposal_id':hashlib.sha256(encode(identity).encode()).hexdigest()[:32],
        **identity,'state':'proposed','applied':False,'tests_run':False,
        'start_line':text[:text.index(before)].count('\n')+1,'line_ending':'CRLF' if newline=='\r\n' else 'LF'}
