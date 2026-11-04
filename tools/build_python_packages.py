"""Build shared Python wheels with a separate, verified development toolchain.

--bootstrap explicitly provisions the pinned builder from PyPI. Normal builds use
no index, install no dependencies and never upgrade the application's environment.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import venv
import zipfile

ROOT=Path(__file__).resolve().parents[1]
VERSIONS={'pip':'26.2.2','setuptools':'84.1.0'}
PACKAGES={'skyra_file_skills':('packages/file-skills','skyra_file_skills/skills/document-reading/SKILL.md'),
          'skyra_coding_service':('services/coding','skyra_coding_service/migrations/')}

def private_directory(path: Path) -> None:
    for parent in (path,*path.parents):
        if parent.exists():
            info=parent.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
                raise ValueError('Linked build directory is unsupported')
    path.mkdir(parents=True,exist_ok=True)

def run(python: Path,args: list[str]) -> None:
    subprocess.run([str(python),'-I','-m','pip','--isolated',*args],cwd=ROOT,check=True,
                   timeout=240,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

def inspect_wheel(path: Path,package: str,required: str) -> dict[str,object]:
    with zipfile.ZipFile(path) as archive:
        names=archive.namelist()
        if len(names)!=len(set(names)) or any(n.startswith(('/', '\\')) or '..' in n.split('/') or '\\' in n for n in names):
            raise ValueError('Invalid wheel paths')
        if not any(n.startswith(required) for n in names) or not any(n.endswith('.dist-info/METADATA') for n in names):
            raise ValueError('Required wheel resources missing')
        for name in names:
            if name.endswith('.py'):compile(archive.read(name),name,'exec')  # Syntax only; never execute.
        metadata=next(archive.read(n).decode() for n in names if n.endswith('.dist-info/METADATA'))
        if 'Version: 0.1.0' not in metadata or package.replace('_','-') not in metadata:
            raise ValueError('Unexpected wheel identity')
    return {'filename':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'files':len(names)}

def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bootstrap',action='store_true')
    args=parser.parse_args()
    base=ROOT/'.runtime/python-builder';private_directory(base)
    env=base/'env';python=env/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if args.bootstrap:
        private_directory(env)
        if not python.is_file():venv.EnvBuilder(with_pip=True).create(env)
        run(python,['install','--no-cache-dir','--only-binary=:all:','--require-hashes',
                    '--index-url','https://pypi.org/simple','-r',str(ROOT/'tools/build-requirements.txt')])
    if not python.is_file():raise ValueError('Run this tool with --bootstrap to provision the separate builder')
    actual=json.loads(subprocess.check_output([str(python),'-I','-c',
        'import json;from importlib.metadata import version;print(json.dumps({n:version(n) for n in ("pip","setuptools")}))'],timeout=15))
    if actual!=VERSIONS:raise ValueError('Builder version mismatch; explicitly bootstrap the pinned toolchain')
    output=base/'wheels';private_directory(output);artifacts=[]
    for package,(directory,required) in PACKAGES.items():
        run(python,['wheel','--no-deps','--no-build-isolation','--no-index','--wheel-dir',str(output),str(ROOT/directory)])
        wheel=output/(package+'-0.1.0-py3-none-any.whl')
        artifacts.append(inspect_wheel(wheel,package,required))
    report={'builder':actual,'artifacts':artifacts,'source':'local workspace','application_environment_modified':False}
    (base/'build-result.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report))

if __name__=='__main__':main()
