"""Request-aware, read-only repository evidence. No shell, hooks, network or source writes."""
import json
from collections import deque
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
from skyra_coding.workspace import relative, checked, BoundaryError
from skyra_file_skills import LocalFiles, TEXT_EXTENSIONS, safe_name, redact
from skyra_file_skills.readers import decode_text
from .canonical import encode

SKIP={'.git','.runtime','node_modules','venv','.venv','dist','build','target','bin','obj',
      '.aws','.ssh','.codex','.idea','.next','.nuxt','coverage','logs','downloads','reports','temp_docx','docprops','_rels'}
TEXT=TEXT_EXTENSIONS
STOP=set('i want understand about integration integrations details source destination please can you check all files project projects give related things mentioned with the and for this that used tech stack what from into how does are have should would could using each now look code again inspect find show me its these those use explain'.split())
def terms(request):
    words=re.findall(r'[A-Za-z][A-Za-z0-9_-]{2,39}|(?<!\d)\d{2,6}(?!\d)',request)
    ordered=sorted(dict.fromkeys(w.lower() for w in words if w.lower() not in STOP),key=lambda w:not w.isdigit())
    return ordered[:12]

def excerpt(path,text,query,commit=None):
    lines=text.splitlines();numbers=[re.compile(r'(?<![0-9a-fA-F])'+re.escape(t)+r'(?![0-9a-fA-F])') for t in query if t.isdigit()]
    matches=[]
    for index,line in enumerate(lines):
        if redact(line)=='[redacted sensitive line]':continue
        score=sum(12 for pattern in numbers if pattern.search(line))+sum(2 for term in query if not term.isdigit() and term in line.lower())
        if score:matches.append((score,index))
    if not matches:return None
    score,index=max(matches,key=lambda item:(item[0],-item[1]));start=max(0,index-3);end=min(len(lines),index+5)
    while end-start>1 and len('\n'.join(redact(line) for line in lines[start:end]))>1000:
        if index-start>=end-index-1 and start<index:start+=1
        else:end-=1
    body='\n'.join(redact(line) for line in lines[start:end])
    result={'path':path,'start_line':start+1,'end_line':end,'content':body,'score':score}
    related=[]
    for number,line in enumerate(lines):
        if not start<=number<end and any(term in line.lower() for term in query) and redact(line)!='[redacted sensitive line]':
            related.append({'line':number+1,'text':redact(line)[:160]})
            if len(related)>=4:break
    if related:result['related_lines']=related
    if commit:result['commit']=commit
    return result

def git_run(git,repo,args,timeout):
    # Disable ambient Git configuration and lazy object fetching. Never invoke a shell.
    env={key:value for key,value in os.environ.items() if not key.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_SYSTEM=os.devnull,
               GIT_TERMINAL_PROMPT='0',GIT_NO_LAZY_FETCH='1',GIT_NO_REPLACE_OBJECTS='1',GIT_PAGER='')
    argv=[git,'--no-pager','--no-optional-locks','-c','core.fsmonitor=false','-c','core.hooksPath='+os.devnull,'-c','core.quotePath=false',*args]
    with tempfile.TemporaryFile() as output:
        child=subprocess.Popen(argv,cwd=repo,env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        deadline=time.monotonic()+timeout
        try:
            while child.poll() is None:
                if time.monotonic()>deadline or os.fstat(output.fileno()).st_size>64000:child.kill();child.wait();return None
                time.sleep(.02)
            if child.returncode:return None
            output.seek(0);data=output.read(64001)
            if len(data)>64000:return None
            return data.decode('utf-8',errors='replace')
        finally:
            if child.poll() is None:child.kill();child.wait()

def git_evidence(root,repositories,query,deadline):
    git=shutil.which('git')
    if not git:return {'available':False,'reason':'Git is not installed','repositories_checked':0,'commits':[]}
    git=str(Path(git).resolve())
    if Path(git).is_relative_to(root):return {'available':False,'reason':'Repository-local Git executable is not trusted','repositories_checked':0,'commits':[]}
    commits=[];checked=0;skipped=0
    history_query=list(query)
    repositories=sorted(repositories,key=lambda repo:(-sum(term in repo.relative_to(root).as_posix().lower() for term in query),str(repo)))
    for repo in repositories[:12]:
        if time.monotonic()>=deadline:skipped+=1;continue
        metadata=repo/'.git'
        try:
            info=metadata.lstat()
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
                skipped+=1;continue
            for entry in ('objects','refs','config'):
                check=(metadata/entry).lstat()
                if stat.S_ISLNK(check.st_mode) or getattr(check,'st_file_attributes',0)&0x400:raise OSError('Linked Git metadata')
            if (metadata/'commondir').exists() or (metadata/'objects/info/alternates').exists():skipped+=1;continue
            config=(metadata/'config').read_text(encoding='utf-8',errors='replace')[:64000]
            if re.search(r'^\s*\[include',config,re.I|re.M):skipped+=1;continue
        except OSError:skipped+=1;continue
        args=['log','--all','--no-show-signature','--max-count=4','--format=%H%x09%s','--name-only']
        if history_query:args+=['--regexp-ignore-case','--fixed-strings',*('--grep='+term for term in history_query)]
        output=git_run(git,repo,args,max(.1,min(1.5,deadline-time.monotonic())));checked+=1
        # Also find changes to matching comments/content, not just commit messages.
        if history_query and time.monotonic()<deadline:
            pattern='|'.join(re.escape(term) if term.isdigit() else ''.join('['+c.lower()+c.upper()+']' if c.isalpha() else re.escape(c) for c in term) for term in history_query)
            changes=git_run(git,repo,['log','--all','--no-show-signature','--max-count=3','--format=%H%x09%s','--name-only','-G',pattern,'--',*('*'+extension for extension in sorted(TEXT))],max(.1,min(1.5,deadline-time.monotonic())))
            output=(output or '')+'\n'+(changes or '')
        if output is None:continue
        current=None
        for line in output.splitlines():
            match=re.match(r'^([a-f0-9]{40,64})\t(.*)',line)
            if match:
                key=(str(repo),match[1])
                current=next((item for item in commits if item['_key']==key),None)
                if current is None:
                    current={'_key':key,'repository':repo.relative_to(root).as_posix() or '.', 'commit':match[1], 'subject':redact(match[2])[:200],'paths':[]};commits.append(current)
            elif current and line and safe_name(Path(line).name):
                try:relative(line)
                except BoundaryError:continue
                if len(current['paths'])<8 and line not in current['paths']:current['paths'].append(line)
    grouped={}
    for item in commits:grouped.setdefault(item['repository'],[]).append(item)
    commits=[]
    while grouped and len(commits)<8:
        for repo in list(grouped):
            commits.append(grouped[repo].pop(0))
            if not grouped[repo]:del grouped[repo]
            if len(commits)>=8:break
    historical=[]
    for item in commits[:4]:
        repo=Path(item['_key'][0])
        for path in sorted(item['paths'],key=lambda path:-sum(term in path.lower() for term in query))[:2]:
            if time.monotonic()>=deadline:break
            output=git_run(git,repo,['cat-file','blob',item['commit']+':'+path],max(.1,min(.5,deadline-time.monotonic())))
            if output and '\x00' not in output:
                evidence=excerpt((repo/path).relative_to(root).as_posix(),output,query,item['commit'])
                if evidence:evidence.pop('score',None);historical.append(evidence)
    for item in commits:item.pop('_key',None)
    return {'available':True,'repositories_checked':checked,'repositories_skipped':skipped+max(0,len(repositories)-12),'commits':commits[:8],'source_excerpts':historical[:4],
            'scope':'Local commit messages and matching source changes only. No fetch, checkout or hooks.'}

def breadth_first(root):
    pending=deque([root]);visited=0
    while pending and visited<3000:
        parent=pending.popleft();visited+=1
        try:
            with os.scandir(parent) as entries:
                names=[];dirs=[]
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):dirs.append(entry.name)
                    else:names.append(entry.name)
        except OSError:continue
        yield str(parent),dirs,names
        pending.extend(parent/name for name in dirs)

def fast_search(root,query,deadline):
    executable=shutil.which('rg')
    if not executable or Path(executable).resolve().is_relative_to(root):return None
    numbers=[term for term in query if term.isdigit()]
    patterns=[]
    if numbers:patterns.append(r'(^|[^0-9a-fA-F])('+ '|'.join(numbers)+r')([^0-9a-fA-F]|$)')
    words=[term for term in query if not term.isdigit()]
    if words:patterns.append('|'.join(re.escape(term) for term in words))
    if not patterns:patterns=[r'TargetFramework|PackageReference|dependencies|devDependencies|requires-python|packageManager']
    output=[];searched=0;complete=True
    for pattern in patterns[:2]:
        if time.monotonic()>=deadline:complete=False;break
        args=[str(Path(executable).resolve()),'--json','--stats','--no-config','--hidden','--ignore-case','--max-count','2','--max-columns','500']
        for extension in sorted(TEXT):args+=['--glob','*'+extension]
        for folder in sorted(SKIP):args+=['--glob','!**/'+folder+'/**']
        for mask in ('**/.*/**','**/*env_variables*/**','**/*secret*','**/*credential*','**/*password*','**/*token*','**/*postman*','**/auth.json','**/connection.json','**/local.settings.json'):
            args+=['--glob','!'+mask]
        args+=['--',pattern,'.']
        with tempfile.TemporaryFile() as capture:
            child=subprocess.Popen(args,cwd=root,stdin=subprocess.DEVNULL,stdout=capture,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            stop=min(deadline,time.monotonic()+2.5)
            while child.poll() is None:
                if time.monotonic()>stop or os.fstat(capture.fileno()).st_size>512000:child.kill();child.wait();complete=False;break
                time.sleep(.02)
            if child.returncode not in (0,1):complete=False
            capture.seek(0)
            for raw in capture.read(512000).decode('utf-8',errors='replace').splitlines():
                try:event=json.loads(raw)
                except ValueError:continue
                data=event.get('data',{})
                if event.get('type')=='summary':searched=max(searched,data.get('stats',{}).get('searches',0))
                if event.get('type')!='match':continue
                path=data.get('path',{}).get('text','').replace('\\','/').removeprefix('./')
                if not path or not safe_name(Path(path).name):continue
                try:checked(root,path)
                except (OSError,BoundaryError):continue
                line=data.get('lines',{}).get('text','');number=data.get('line_number')
                if not isinstance(number,int) or number<1:continue
                score=sum(12 for term in numbers if re.search(r'(?<![0-9a-fA-F])'+term+r'(?![0-9a-fA-F])',line))+sum(2 for term in words if term in line.lower())
                output.append({'path':path,'start_line':number,'end_line':number,'content':redact(line.rstrip()),'score':score})
    return {'matches':output,'searched':searched,'complete':complete}

def component(path):return path.split('/')[0] if '/' in path else '(root)'

def inspect(root,request):
    started=time.monotonic();deadline=started+16;query=terms(request)
    reader=LocalFiles(root)
    candidates=[];repositories=[];scanned=0;bytes_read=0;skipped=0;limited=False;inventory=[];components=set();paths=[]
    for directory,dirs,names in breadth_first(root):
        if time.monotonic()>started+3 or len(paths)>=10000:limited=True;break
        parent=Path(directory)
        if (parent/'.git').exists():repositories.append(parent)
        clean=[]
        for name in sorted(dirs):
            path=parent/name
            try:info=path.lstat()
            except OSError:continue
            if name.lower() in SKIP or name.startswith('.') or 'env_variables' in name.lower():continue
            if not stat.S_ISLNK(info.st_mode) and not getattr(info,'st_file_attributes',0)&0x400:clean.append(name)
        dirs[:]=clean
        for name in sorted(names):
            if not safe_name(name):skipped+=1;continue
            rel=(parent/name).relative_to(root).as_posix()
            if len(rel)>300:skipped+=1;continue
            paths.append(rel)
            if '/' in rel:components.add(component(rel))
    accelerated=fast_search(root,query,min(started+8,deadline))
    if accelerated:
        candidates=accelerated['matches'];scanned=accelerated['searched'];limited|=not accelerated['complete']
    # Read the best complete files for context around search matches, balanced by component.
    def rank(path):
        return sum(20 for term in query if term in path.lower())
    matched={item['path'] for item in candidates}
    ordered=sorted(paths,key=lambda path:(path not in matched,-rank(path),path))
    buckets={}
    for path in ordered:buckets.setdefault(component(path),[]).append(path)
    balanced=[]
    while buckets:
        for group in sorted(buckets,key=lambda group:(-rank(buckets[group][0]),group)):
            balanced.append(buckets[group].pop(0))
            if not buckets[group]:del buckets[group]
    enriched=set();fallback=[]
    for rel in balanced:
        if time.monotonic()>started+10:limited=True;break
        if accelerated and matched and rel not in matched and Path(rel).suffix.lower() not in {'.csproj','.toml'} and Path(rel).name!='package.json':continue
        if bytes_read>=32_000_000:limited=True;break
        path=root/rel
        try:
            info=path.lstat()
            if info.st_size>262144 or not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or getattr(info,'st_file_attributes',0)&0x400:skipped+=1;continue
            data=reader.read_bytes(rel)
            text,_encoding=decode_text(data);bytes_read+=len(data)
            if not accelerated:scanned+=1
        except (OSError,ValueError,BoundaryError):skipped+=1;continue
        evidence=excerpt(rel,text,query)
        if evidence:
            candidates=[item for item in candidates if item['path']!=rel];candidates.append(evidence);enriched.add(rel);matched.add(rel)
        elif Path(rel).name in {'package.json','pyproject.toml','requirements.txt','cargo.toml','go.mod'} or Path(rel).suffix.lower()=='.csproj':
            if Path(rel).name=='package.json':
                try:
                    value=json.loads(text);text=json.dumps({key:sorted(value[key])[:50] for key in ('dependencies','devDependencies') if isinstance(value.get(key),dict)},indent=2)
                except (ValueError,AttributeError):continue
            candidates.append({'path':rel,'content':'\n'.join(redact(line) for line in text.splitlines()[:8])[:900],'score':1,'evidence_kind':'manifest_summary'})
        elif not matched and len(fallback)<12:
            lines=[]
            for line in text.splitlines()[:16]:
                rendered=redact(line)
                if len('\n'.join(lines+[rendered]))>1000:break
                lines.append(rendered)
            if lines:fallback.append({'path':rel,'start_line':1,'end_line':len(lines),'content':'\n'.join(lines),'score':0})
        if accelerated and len(enriched)>=30:break
    if not matched:
        candidates.extend(fallback[:max(0,12-len(candidates))])
    specific=[term for term in query if not term.isdigit()]
    for item in candidates:
        item['score']+=sum(12*item['path'].lower().count(term)+12*(term in Path(item['path']).name.lower()) for term in specific)
    candidates.sort(key=lambda item:-item['score']);selected=[];groups={} 
    for item in candidates:
        group=component(item['path'])
        if any(old['path']==item['path'] for old in groups.get(group,[])):continue
        groups.setdefault(group,[]).append(item)
    while groups and len(selected)<12:
        for group in sorted(groups,key=lambda group:(-groups[group][0]['score'],group)):
            selected.append(groups[group].pop(0))
            if not groups[group]:del groups[group]
            if len(selected)>=12:break
    history=git_evidence(root,repositories,query,deadline)
    result={'available':True,'query_terms':query,'files':[item['path'] for item in selected[:12]],'components':sorted(components)[:24],
            'source_excerpts':selected,'source_contents_read':bool(selected),'git_history':history,
            'coverage':{'text_files_searched':scanned,'eligible_files_indexed':len(paths),'bytes_read_for_excerpts':bytes_read,'files_skipped':skipped,'truncated':limited,'matched_files':len(matched) if accelerated else len(candidates),'search_engine':'ripgrep' if accelerated else 'bounded-python'},
            'scope':'Read-only selected-folder search including comments, relevant source excerpts and local Git evidence. Secrets, generated and ignored files excluded.'}
    for item in selected:item.pop('score',None)
    while len(encode(result).encode())>11500:
        if len(result['source_excerpts'])>6:result['source_excerpts'].pop()
        elif result['git_history'].get('source_excerpts'):result['git_history']['source_excerpts'].pop()
        elif result['git_history']['commits']:result['git_history']['commits'].pop()
        elif result['files']:result['files'].pop()
        elif result['source_excerpts']:result['source_excerpts'].pop()
        else:break
        result['evidence_truncated']=True
    return result
