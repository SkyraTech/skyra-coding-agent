"""Inventory known product/parser native files. Hashes are not vulnerability verdicts."""
from datetime import datetime, timezone
import hashlib
from importlib.metadata import distributions
import json
from pathlib import Path
import stat

ROOT=Path(__file__).resolve().parents[1]

def entry(path: Path,base: Path,component: str,version: str) -> dict[str,object]:
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400 or path.is_symlink():
        raise ValueError('Linked or nonregular inventory file')
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda:stream.read(1024*1024),b''):digest.update(data)
    after=path.stat()
    if (info.st_size,info.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('Inventory file changed')
    return {'component':component,'version':version,'path':path.relative_to(base).as_posix(),
            'size_bytes':info.st_size,'sha256':digest.hexdigest()}

def inventory() -> dict[str,object]:
    items=[];missing=[]
    executable=ROOT/'target/release/skyra-code.exe'
    if executable.is_file():items.append(entry(executable,executable.parent,'skyra-code','0.1.0'))
    else:missing.append('Windows release executable')
    site=ROOT/'.runtime/document-reader-env/Lib/site-packages'
    if site.is_dir():
        for dist in distributions(path=[str(site)]):
            for name in dist.files or []:
                if name.suffix.lower() not in {'.dll','.pyd','.so','.dylib'}:continue
                path=Path(dist.locate_file(name)).resolve()
                if path.is_relative_to(site.resolve()) and path.is_file():
                    items.append(entry(path,site,dist.metadata['Name'],dist.version))
    else:missing.append('Isolated reader environment')
    ocr=Path('C:/Program Files/Tesseract-OCR')
    if ocr.is_dir():
        for path in sorted(ocr.iterdir()):
            if path.is_file() and path.suffix.lower() in {'.exe','.dll'}:
                items.append(entry(path,ocr,'local Tesseract distribution','installed binary; DLL component versions unresolved'))
        for name in ('eng.traineddata','osd.traineddata'):
            path=ocr/'tessdata'/name
            if path.is_file():items.append(entry(path,ocr,'local OCR language data','unversioned; hash identified'))
    else:missing.append('Local Tesseract distribution')
    return {'time_utc':datetime.now(timezone.utc).isoformat(),'platform':'Windows x64 local development',
        'scope':'release executable, installed reader native extensions and local OCR distribution',
        'files':sorted(items,key=lambda row:(row['component'],row['path'])),'missing':missing,
        'not_covered':['system WebView2/Windows components','native advisory/license/component-version adjudication',
                       'loaded-module reachability','complete release SBOM','signature/trust verification'],
        'status':'inventory_only' if not missing else 'incomplete_inventory'}

if __name__=='__main__':
    report=inventory();output=ROOT/'.runtime/security';output.mkdir(parents=True,exist_ok=True)
    (output/'native-inventory.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({'files':len(report['files']),'missing':report['missing'],'status':report['status']}))
