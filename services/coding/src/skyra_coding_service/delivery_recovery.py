"""Owner-reviewed observations resolve uncertain file effects; never write/replay source."""
import hashlib
from pathlib import Path

# Primary Coding Agent errors, responses, and canonical coding tools
from .canonical import encode
from .proposal_delivery import saved, view_for
from .proposal_review import ID, digest
from .responses import parse_object
from .workspaces import _directory

# Legacy Jarvis compatibility boundary (targeting solely ModuleNotFoundError for standalone decoupling)
try:
    from jarvis_core import Conflict, Denied
except ModuleNotFoundError as e:
    if e.name is None or (e.name != "jarvis_core" and not e.name.startswith("jarvis_core.")):
        raise
    from .errors import Conflict, Denied
from .errors import Conflict as CodingConflict, Denied as CodingDenied

def file_digest(data: bytes) -> str:
    """Cryptographic SHA-256 digest of file content bytes."""
    return hashlib.sha256(data).hexdigest()

def checked(root: str | Path, name: str) -> Path:
    """Checked path inside workspace root."""
    return (Path(root) / name).resolve()

def read_bytes(root: str | Path, name: str) -> bytes:
    """Read regular file bytes within root."""
    return checked(root, name).read_bytes()

UNCERTAIN={'failed','interrupted','cancellation_unconfirmed'}


def source_hashes(root,baseline):
    return {name:file_digest(read_bytes(root,name)) if expected!='absent' else ('absent' if not checked(root,name).exists() else 'present') for name,expected in baseline.items()}


def saved_recovery(core,chat,proposal):
    row=core.db.execute('SELECT id,content FROM messages WHERE conversation=? AND request_id=?',(chat,'change-recovery:'+proposal)).fetchone()
    if row is None:return None
    value=parse_object(row['content'],16000)
    if value.get('kind')!='coding.source_delivery_reconciled' or value.get('proposal_id')!=proposal:raise Conflict('Recovery record changed')
    return value


def resolution(review,core,actor,chat,proposal,task,plan):
    try:return _resolution(review,core,actor,chat,proposal,task,plan)
    except (KeyError,TypeError,RecursionError):raise Conflict('Recovery evidence needs reconciliation') from None


def _resolution(review,core,actor,chat,proposal,task,plan):
    receipt=saved_recovery(core,chat,proposal)
    if receipt is None:return None
    proof=receipt['plan'];reference=receipt['evidence']
    if proof['task_id']!=task['id'] or proof['attempt_state']!=task['state'] or proof['delivery_sha256']!=digest(plan) or proof['project']!=task['project'] or proof['chat']!=chat or proof['proposal_id']!=proposal or proof['classification'] not in {'tested_version','baseline_version'}:raise Conflict('Recovery scope changed')
    artifact=review.worker.evidence(reference);result=artifact.get('result',{})
    if artifact.get('task_id')!=task['id'] or artifact.get('operation')!='delivery_reconciliation' or result!={'passed':True,'proof':proof}:raise Conflict('Recovery evidence changed')
    if not core.db.execute("SELECT 1 FROM events WHERE project=? AND subject=? AND kind=?",(task['project'],receipt['recovery_id'],'chat_delivery.reconciled:'+receipt['review_sha256'])).fetchone():raise Conflict('Recovery audit unavailable')
    project,_,_,root=review._owned_proposal(core,actor,chat,proposal)
    if project!=task['project']:raise Denied('Recovery outside project')
    current=False
    try:current=digest(source_hashes(root,plan['baseline']))==proof['source_sha256']
    except (OSError,ValueError):pass
    return {'id':receipt['recovery_id'],'request_id':receipt['request_id'],'classification':proof['classification'],'current_matches':current}


class DeliveryRecovery:
    def __init__(self,delivery):self.delivery=delivery;self.review=delivery.review

    def _intent(self,request):
        if not isinstance(request,str) or not ID.fullmatch(request):raise ValueError('Stable recovery intent required')

    def _loaded(self,core,caller,chat,proposal):
        project,_,p,root=self.review._load(core,caller,chat,proposal)
        receipt=saved(core,chat,proposal)
        if receipt is None:raise Conflict('Approved source delivery required')
        task=core.task(caller.actor,receipt['task_id']);plan=parse_object(task['payload'],128000)
        # Validate task/approval identity before inspecting any evidence directory.
        self.delivery.status(core,caller,chat,proposal)
        return project,p,root,receipt,task,plan

    def preview(self,core,caller,chat,proposal):
        project,p,root,receipt,task,plan=self._loaded(core,caller,chat,proposal)
        if saved_recovery(core,chat,proposal) is not None:return {'available':False,'reason':'already_recorded','receipt':self.delivery.status(core,caller,chat,proposal)}
        if task['state'] not in UNCERTAIN:return {'available':False,'reason':'attempt_not_settled','receipt':None}
        try:
            _,_,_,_,view=view_for(self.review,core,caller.actor,chat,proposal)
            canonical=view.delivery.preview(core,caller.actor,receipt['run_id'],task['resource'],source_check=False,require_source_grant=False)
            if canonical['plan']!=plan:raise Conflict('Tested delivery manifest changed')
            source=source_hashes(root,plan['baseline'])
            classification='tested_version' if source==plan['inputs'] else 'baseline_version' if source==plan['baseline'] else None
            if classification is None:return {'available':False,'reason':'source_diverged','receipt':None}
            _directory(str(self.review.worker.evidence_root))
            journal=self.review.worker.evidence_root/('delivery-'+task['id']);journal_sha=None;backup_sha=None
            try:journal.lstat();journal_present=True
            except FileNotFoundError:journal_present=False
            if journal_present:
                _directory(str(journal))
                raw=read_bytes(journal,'journal.json');value=parse_object(raw.decode('utf-8'),160000)
                if value.get('task')!=task['id'] or value.get('manifest_sha256')!=canonical['sha256'] or value.get('plan')!=plan or value.get('state') not in {'prepared','applying','delivered','blocked_or_partial'} or not isinstance(value.get('written'),list) or value['written'] not in [[],[p['path']]] or value.get('next') not in {None,p['path']}:raise Conflict('Journal identity changed')
                _directory(str(journal/'before'))
                backup=read_bytes(journal/'before',p['path']);backup_sha=file_digest(backup)
                if backup_sha!=p['source_sha256']:raise Conflict('Original backup changed')
                journal_sha=file_digest(raw)
                if classification=='tested_version' and not (value['written']==[p['path']] or value.get('next')==p['path']):raise Conflict('Journal does not confirm the source-write boundary')
            elif classification=='tested_version':
                return {'available':False,'reason':'evidence_unavailable','receipt':None}
            policy=core._owned(caller.actor,project)
            proof={'chat':chat,'project':project,'proposal_id':proposal,'task_id':task['id'],'run_id':receipt['run_id'],
                   'attempt_state':task['state'],'classification':classification,'path':p['path'],
                   'source_sha256':digest(source),'journal_sha256':journal_sha,'backup_sha256':backup_sha,
                   'delivery_sha256':canonical['sha256'],'policy_version':policy['version'],
                   'scope':'delivery_observation','source_writes':False}
            return {'available':True,'reason':'review_required','plan':proof,'sha256':digest([caller.token_sha256,proof]),'receipt':None}
        except (OSError,ValueError,KeyError,TypeError,RecursionError):
            return {'available':False,'reason':'evidence_unavailable','receipt':None}

    def confirm(self,core,caller,chat,proposal,expected_sha256,request_id,acknowledge_observation):
        self._intent(request_id)
        if acknowledge_observation is not True:raise Denied('Explicit recovery observation review required')
        with self.review.lock,core.transaction():
            project,_,_,_,task,_=self._loaded(core,caller,chat,proposal)
            prior=saved_recovery(core,chat,proposal)
            if prior is not None:
                if prior['request_id']!=request_id or prior['review_sha256']!=expected_sha256:raise Conflict('Another recovery intent owns this delivery')
                return self.delivery.status(core,caller,chat,proposal)
            subject=digest([caller.actor,chat,proposal,request_id])
            if core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='chat_delivery.recovery_withdrawn' AND subject=?",(project,subject)).fetchone():raise Conflict('Recovery intent withdrawn')
            observation=self.preview(core,caller,chat,proposal)
            if not observation['available'] or observation['sha256']!=expected_sha256:raise Conflict('Review the current source and journal observations')
            proof=observation['plan'];artifact=self.review.worker._report(task['id'],'delivery_reconciliation',{'passed':True,'proof':proof})
            recovery=digest([task['id'],request_id,expected_sha256])[:32]
            receipt={'kind':'coding.source_delivery_reconciled','proposal_id':proposal,'request_id':request_id,'recovery_id':recovery,
                     'review_sha256':expected_sha256,'evidence':artifact['evidence'][0],'plan':proof}
            core._event(project,'chat_delivery.reconciled:'+expected_sha256,recovery)
            core.append_message(caller.actor,chat,'tool',encode(receipt),'change-recovery:'+proposal)
            return self.delivery.status(core,caller,chat,proposal)

    def request(self,core,caller,chat,proposal,request_id):
        self._intent(request_id);project,_,_,_,_,_=self._loaded(core,caller,chat,proposal)
        prior=saved_recovery(core,chat,proposal)
        if prior is not None:
            if prior['request_id']!=request_id:raise Conflict('Another recovery intent owns this delivery')
            return {'withdrawn':False,'receipt':self.delivery.status(core,caller,chat,proposal)}
        subject=digest([caller.actor,chat,proposal,request_id])
        return {'withdrawn':core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='chat_delivery.recovery_withdrawn' AND subject=?",(project,subject)).fetchone() is not None,'receipt':None}

    def withdraw(self,core,caller,chat,proposal,request_id):
        with self.review.lock,core.transaction():
            result=self.request(core,caller,chat,proposal,request_id)
            if result['receipt'] is None and not result['withdrawn']:
                core._event(core.conversation_project(caller.actor,chat),'chat_delivery.recovery_withdrawn',digest([caller.actor,chat,proposal,request_id]));result['withdrawn']=True
            return result
