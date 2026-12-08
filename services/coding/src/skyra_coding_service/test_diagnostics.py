"""Lossy, allowlisted locations from untrusted test output; never return raw text."""
import re
from skyra_file_skills.readers import redact,safe_name

MAX_OUTPUT=262144
MAX_LINES=1024
MAX_LOCATIONS=8
TERMINATIONS={'timeout','output_limit','cleanup_unconfirmed','cancelled','deadline'}
PYTHON=re.compile(r'^\s*File "([^"\r\n]{1,1024})", line ([0-9]{1,7})(?:, in .*)?$')
COMPILER=re.compile(r'^(.{1,1024}?)\(([0-9]{1,7})(?:,[0-9]{1,7})?\): (?:error|warning) ((?:TS|CS)[0-9]{3,5}):')
LOCATION=re.compile(r'^\s*(?:-->\s*)?([^\r\n]{1,1024}?):([0-9]{1,7})(?::[0-9]{1,7})?(?::|\s|$)')


def summarize(value,selected,confirmed):
    result={'origin':'untrusted_test_output','coverage':'bounded','categories':[],
            'locations':[],'limited':False,'available':False}
    if not confirmed or not isinstance(value,dict):return result
    output=value.get('output')
    if not isinstance(output,str):return result
    result['available']=True
    result['limited']=len(output)>MAX_OUTPUT or value.get('output_truncated') is True
    output=output[:MAX_OUTPUT]
    lines=output.splitlines()
    if len(lines)>MAX_LINES:
        lines=lines[:MAX_LINES//2]+lines[-MAX_LINES//2:];result['limited']=True
    allowed=[]
    for path in selected:
        if not isinstance(path,str) or not path or len(path)>512 or '\\' in path or ':' in path or path.startswith('/') or any(part in {'','.','..'} for part in path.split('/')) or not safe_name(path.split('/')[-1]) or any(not safe_name(part+'.txt') for part in path.split('/')[:-1]) or redact(path)!=path:continue
        allowed.append(path)
    categories=set();locations=[]
    reason=value.get('termination')
    if isinstance(reason,str) and reason in TERMINATIONS:categories.add(reason)
    for line in lines:
        # Classification discards all assertion values, exception text and identifiers.
        if re.match(r'^\s*(?:AssertionError:|FAIL:)',line):categories.add('assertion')
        if re.match(r'^\s*(?:SyntaxError|IndentationError|TabError):',line):categories.add('syntax')
        if re.match(r'^\s*(?:ImportError|ModuleNotFoundError):',line):categories.add('import')
        match=COMPILER.match(line);code=None
        if match:code=match[3];categories.add('compiler')
        else:match=PYTHON.match(line) or LOCATION.match(line)
        if not match:continue
        candidate=match[1].replace('\\','/');number=int(match[2])
        # Absolute execution-copy prefixes never leave this boundary. Ambiguous suffixes are omitted.
        matches=[path for path in allowed if candidate==path or candidate.endswith('/'+path)]
        if len(matches)!=1 or not 1<=number<=1000000:continue
        location={'path':matches[0],'line':number}
        if code is not None:location['code']=code
        if location in locations:continue
        if len(locations)>=MAX_LOCATIONS:result['limited']=True;continue
        locations.append(location)
    if not categories and type(value.get('exit_code')) is int and value['exit_code']!=0:categories.add('process_failure')
    result['categories']=sorted(categories);result['locations']=locations
    return result
