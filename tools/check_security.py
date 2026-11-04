"""Repeatable local Python SAST and source secret scan. No network verification.

Findings require human triage; they are not silently allowlisted. Private reports
omit source snippets and secret values. Dependency/native/JS/Rust analysis is separate.
"""
import collections
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]

def invoke(python: Path,args: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run([str(python),'-I',*args],cwd=ROOT,capture_output=True,timeout=180,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

def main() -> int:
    python=ROOT/'.runtime/security-tools-env'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not python.is_file():raise ValueError('Install tools/security-requirements.txt in .runtime/security-tools-env first')
    versions=json.loads(invoke(python,['-c','import json;from importlib.metadata import version;print(json.dumps({n:version(n) for n in ("bandit","detect-secrets")}))']).stdout)
    if versions!={'bandit':'1.9.4','detect-secrets':'1.5.0'}:raise ValueError('Scanner version mismatch; install pinned security requirements')
    output=ROOT/'.runtime/security';output.mkdir(parents=True,exist_ok=True)
    result=invoke(python,['-m','bandit','-r','packages/file-skills/src','services/coding/src','-f','json','-q'])
    if result.returncode not in (0,1):raise RuntimeError('Static analysis did not complete')
    raw=json.loads(result.stdout)
    fields=('test_id','test_name','issue_severity','issue_confidence','filename','line_number','more_info')
    static={'results':[{key:item[key] for key in fields} for item in raw['results']],
            'errors':[{'filename':item.get('filename'),'reason':'scanner could not parse file'} for item in raw['errors']],'metrics':raw['metrics']}
    (output/'python-static.json').write_text(json.dumps(static,indent=2),encoding='utf-8')
    files=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT).decode().split('\0')
    files=[name for name in dict.fromkeys(files) if name and (ROOT/name).is_file()]
    findings={};errors=[]
    for offset in range(0,len(files),60):
        result=invoke(python,['-m','detect_secrets','scan','--no-verify',*files[offset:offset+60]])
        if result.returncode:errors.append({'batch':offset,'exit_code':result.returncode});continue
        findings.update(json.loads(result.stdout)['results'])
    secrets={'mode':'local --no-verify','scope':'tracked/non-ignored untracked source; not ignored private state/history',
             'files_requested':len(files),'results':findings,'errors':errors}
    (output/'source-secrets.json').write_text(json.dumps(secrets,indent=2),encoding='utf-8')
    summary={'time_utc':datetime.now(timezone.utc).isoformat(),'scanners':versions,'static_findings':dict(collections.Counter(x['issue_severity'] for x in static['results'])),
        'secret_candidates':sum(len(v) for v in findings.values()),'files_requested':len(files),
        'scan_errors':len(errors)+len(static['errors']),'status':'needs_review' if findings or static['results'] else 'no_findings',
        'not_covered':['dependency advisories','native DLLs','JS/Rust SAST','Git history','penetration testing']}
    if summary['scan_errors']:summary['status']='incomplete'
    (output/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(json.dumps(summary))
    return 2 if summary['scan_errors'] else 1 if summary['status']=='needs_review' else 0

if __name__=='__main__':sys.exit(main())
