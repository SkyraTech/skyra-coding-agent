"""Private bounded document worker. No paths, cloud clients, keys or plugin loading."""
import base64
import hashlib
import json
import sys
import os
from ..worker_limits import apply_limits
from ..formats.word.inspect import inspect_word,markdown
from ..formats.word.author import create_word,edit_word


def run(request):
    if not isinstance(request,dict) or set(request)!={'operation','input','spec','target'}:raise ValueError()
    operation=request['operation'];encoded=request['input'];spec=request['spec'];target=request['target']
    if operation not in {'inspect','read','create','edit','convert'}:raise ValueError()
    if operation=='create':
        if encoded is not None or target is not None:raise ValueError()
        original=None;output=create_word(spec)
    else:
        if not isinstance(encoded,str) or len(encoded)>1_400_000:raise ValueError()
        original=base64.b64decode(encoded,validate=True)
        if operation=='edit':
            if target is not None:raise ValueError()
            output=edit_word(original,spec)
        else:
            if spec is not None or (operation=='inspect' and target is not None) or (operation=='read' and target!='md') or (operation=='convert' and target not in {'md','json'}):raise ValueError()
            output=original
    document=inspect_word(output);artifacts=[]
    if operation in {'create','edit'}:format='docx';content=output;media='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    elif operation in {'read','convert'}:
        format=target;content=(markdown(document) if target=='md' else json.dumps(document,ensure_ascii=False,allow_nan=False,indent=2)).encode();media='text/markdown' if target=='md' else 'application/json'
    else:format=None
    if format:artifacts.append({'format':format,'media_type':media,'data':base64.b64encode(content).decode(),'sha256':hashlib.sha256(content).hexdigest()})
    return {'schema_version':1,'operation':operation,'source_sha256':hashlib.sha256(original).hexdigest() if original is not None else None,'document':document,'artifacts':artifacts}


def main():
    try:
        apply_limits()
        import docx  # Load native parser dependencies before denying dynamic loads.
        if docx.__version__!='1.2.0':raise ValueError('Document engine version unavailable')
        def audit(event,args):
            if event.startswith(('socket.','subprocess.')) or event in {'os.system','os.exec','os.posix_spawn','ctypes.dlopen','os.mkdir','os.remove','os.rename','os.rmdir','os.link','os.symlink'}:raise PermissionError('Document worker authority blocked')
            if event=='open' and len(args)>2 and type(args[2]) is int and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):raise PermissionError('Document worker file writes blocked')
        sys.addaudithook(audit)
        raw=sys.stdin.buffer.read(1_700_001)
        if len(raw)>1_700_000:raise ValueError()
        result=run(json.loads(raw));encoded=json.dumps(result,ensure_ascii=False,allow_nan=False).encode()
        if len(encoded)>2_400_000:raise ValueError()
        sys.stdout.buffer.write(encoded)
    except Exception:
        sys.stdout.write('{"error":"document_operation_unavailable"}')
        return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
