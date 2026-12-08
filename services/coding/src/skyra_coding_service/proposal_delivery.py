"""Chat-scoped owner review around the canonical journalled source writer."""
import json
import os

# Primary Coding Agent errors, responses, and canonical coding tools
from .canonical import encode, checksum
from .proposal_review import ID, digest
from .responses import parse_object
from .revision_snapshot import resolve, scoped_worker

# Legacy Jarvis compatibility boundary (targeting solely ModuleNotFoundError for standalone decoupling)
try:
    from jarvis_core import Conflict, Denied
except ModuleNotFoundError as e:
    if e.name is None or (e.name != "jarvis_core" and not e.name.startswith("jarvis_core.")):
        raise
    from .errors import Conflict, Denied
from .errors import Conflict as CodingConflict, Denied as CodingDenied


def saved(core,chat,proposal):
    row=core.db.execute('SELECT content FROM messages WHERE conversation=? AND request_id=?',(chat,'change-delivery:'+proposal)).fetchone()
    if row is None:return None
    value=parse_object(row['content'],16000)
    if value.get('kind')!='coding.source_delivery_approved' or value.get('proposal_id')!=proposal:raise Conflict('Delivery approval changed')
    return value


def view_for(review,core,actor,chat,proposal):
    project,_,p,root=review._owned_proposal(core,actor,chat,proposal)
    approval=review._receipt(core,chat,proposal)
    if approval is None:raise Conflict('Verified approval required')
    plan=approval['plan']
    if plan['project']!=project or plan['chat']!=chat or plan['proposal_id']!=proposal or plan['proposal_sha256']!=digest(p):raise Conflict('Verified scope changed')
    workspace=resolve(review.worker,project,proposal,plan)
    return project,p,root,approval,scoped_worker(review.worker,project,plan['resource'],workspace)


def record(review,core,actor,chat,proposal,loaded=None):
    project,_,p,root=loaded or review._owned_proposal(core,actor,chat,proposal)
    receipt=saved(core,chat,proposal)
    if receipt is None:return None
    task=core.task(actor,receipt['task_id']);plan=parse_object(task['payload'],128000)
    expected=receipt['plan']
    try:
        from skyra_coding.delivery import checksum as delivery_checksum
    except ModuleNotFoundError:
        delivery_checksum = checksum
    if task['project']!=project or task['action']!='write' or task['resource']!=expected['target'] or plan.get('operation')!='deliver' or plan.get('run')!=receipt['run_id'] or delivery_checksum(plan)!=expected['delivery_sha256'] or expected['proposal_sha256']!=digest(p):raise Conflict('Delivery receipt scope changed')
    from .delivery_recovery import resolution
    recovery=resolution(review,core,actor,chat,proposal,task,plan)
    references=json.loads(task['evidence'] or '[]');written=[];outcome='pending'
    if recovery:
        outcome='delivered' if recovery['classification']=='tested_version' else 'not_applied'
        if outcome=='delivered':written=[p['path']]
    elif task['state']=='cancelled':outcome='cancelled'
    elif task['state'] in {'failed','interrupted','cancellation_unconfirmed'}:outcome='reconciliation_required'
    elif task['state']=='succeeded':
        evidence=review.worker.evidence(references[0]) if len(references)==1 else {}
        result=evidence.get('result',{})
        if evidence.get('task_id')!=task['id'] or evidence.get('operation')!='deliver' or result.get('passed') is not True or result.get('state')!='delivered' or result.get('manifest_sha256')!=expected['delivery_sha256'] or result.get('written')!=[p['path']]:raise Conflict('Successful delivery evidence unavailable')
        written=[p['path']];outcome='delivered'
    current=None
    if outcome=='delivered':
        try:
            from skyra_coding.workspace import read_bytes,digest as file_digest
            current=file_digest(read_bytes(root,p['path']))==p['proposed_sha256']
        except (OSError,ValueError):current=False
    approval=None
    if task['state']=='waiting_approval':
        row=core.db.execute("SELECT id FROM approvals WHERE task=? AND state='pending' ORDER BY rowid DESC LIMIT 1",(task['id'],)).fetchone()
        if row is not None:approval=row['id']
    return {'chat':chat,'proposal_id':proposal,'request_id':receipt['request_id'],'run_id':receipt['run_id'],
            'task_id':task['id'],'state':task['state'],'outcome':outcome,'written':written,
            'source_current':current,'approval_id':approval,**({'recovery':recovery} if recovery else {}),'scope':'project_source'}


class ProposalDelivery:
    def __init__(self,review):self.review=review

    def status(self,core,caller,chat,proposal):
        loaded=self.review._load(core,caller,chat,proposal)
        return record(self.review,core,caller.actor,chat,proposal,loaded)

    def preview(self,core,caller,chat,proposal):
        project,row,p,root=self.review._load(core,caller,chat,proposal)
        prior=self.status(core,caller,chat,proposal)
        if prior is not None:return {'available':False,'reason':'already_requested','receipt':prior}
        status=self.review.status(core,caller,chat,proposal)
        if status is None or status['state']!='completed' or not status['integrity_confirmed'] or len(status['checks'])!=2 or not status['checks'][-1]['passed']:raise Conflict('Successful verified snapshot required')
        project,p,root,approval,view=view_for(self.review,core,caller.actor,chat,proposal)
        policy=core._owned(caller.actor,project)
        if policy['mode'] not in {'ask','full'}:raise Denied('Source write review unavailable')
        resource=approval['plan']['resource']
        if core.db.execute("SELECT 1 FROM coding_runs WHERE project=? AND resource=? AND state NOT IN ('failed','ready_for_review','cancelled')",(project,resource)).fetchone():raise Conflict('Resolve active coding work before source delivery')
        targets=sorted(target for (prj,target),(space,directory) in view.delivery.targets.items() if prj==project and space==resource and os.path.normcase(str(directory))==os.path.normcase(str(root)))
        if not targets:raise Denied('Registered project-source target required')
        target=targets[0]
        delivery=view.delivery.preview(core,caller.actor,status['run_id'],target,require_source_grant=False)
        changes=delivery['plan']['changes']
        if len(changes)!=1 or changes[0]['path']!=p['path'] or changes[0]['before_sha256']!=p['source_sha256'] or changes[0]['sha256']!=p['proposed_sha256']:raise Conflict('Delivery differs from the approved proposal')
        plan={'chat':chat,'project':project,'proposal_id':proposal,'proposal_message_id':row['id'],
              'proposal_sha256':digest(p),'run_id':status['run_id'],'target':target,
              'delivery_sha256':delivery['sha256'],'policy_version':policy['version'],'permission_mode':policy['mode'],
              'grants_source_write':target not in json.loads(policy['resources']),
              'path':p['path'],'source_sha256':p['source_sha256'],'proposed_sha256':p['proposed_sha256'],
              'before':p['before'],'after':p['after'],'scope':'project_source'}
        return {'available':True,'reason':'review_required','plan':plan,'sha256':digest([caller.token_sha256,plan]),'receipt':None}

    def confirm(self,core,caller,chat,proposal,expected_sha256,request_id,allow_source_write):
        if not isinstance(request_id,str) or not ID.fullmatch(request_id):raise ValueError('Stable delivery intent required')
        if allow_source_write is not True:raise Denied('Explicit project-source consent required')
        with self.review.lock,core.transaction():
            project,_,_,_=self.review._load(core,caller,chat,proposal)
            prior=saved(core,chat,proposal)
            if prior is not None:
                if prior['request_id']!=request_id or prior['review_sha256']!=expected_sha256:raise Conflict('Another delivery intent owns this proposal')
                return self.status(core,caller,chat,proposal)
            subject=digest([caller.actor,chat,proposal,request_id])
            if core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='chat_delivery.withdrawn' AND subject=?",(project,subject)).fetchone():raise Conflict('Delivery intent withdrawn')
            review=self.preview(core,caller,chat,proposal)
            if not review['available'] or review['sha256']!=expected_sha256:raise Conflict('Review current tested changes and source')
            plan=review['plan'];policy=core._owned(caller.actor,project)
            resources=json.loads(policy['resources'])
            if plan['target'] not in resources:core.set_policy(caller.actor,project,policy['mode'],[*resources,plan['target']],expected_version=plan['policy_version'])
            _,_,_,_,view=view_for(self.review,core,caller.actor,chat,proposal)
            result=view.delivery.prepare(core,caller.actor,plan['run_id'],plan['target'],plan['delivery_sha256'],'chat-source:'+subject)
            core._event(project,'coding_delivery.reviewed:'+expected_sha256,result['id'])
            core._event(project,'coding_delivery.queued',result['id'])
            receipt={'kind':'coding.source_delivery_approved','proposal_id':proposal,'request_id':request_id,
                     'review_sha256':expected_sha256,'task_id':result['id'],'run_id':plan['run_id'],'plan':plan}
            core.append_message(caller.actor,chat,'tool',encode(receipt),'change-delivery:'+proposal)
            return self.status(core,caller,chat,proposal)

    def request(self,core,caller,chat,proposal,request_id):
        if not isinstance(request_id,str) or not ID.fullmatch(request_id):raise ValueError('Invalid delivery intent')
        project,_,_,_=self.review._load(core,caller,chat,proposal)
        result=self.status(core,caller,chat,proposal)
        if result is not None and result['request_id']!=request_id:raise Conflict('Another delivery intent owns this proposal')
        subject=digest([caller.actor,chat,proposal,request_id])
        withdrawn=core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='chat_delivery.withdrawn' AND subject=?",(project,subject)).fetchone() is not None
        return {'withdrawn':withdrawn,'receipt':result}

    def withdraw(self,core,caller,chat,proposal,request_id):
        with self.review.lock,core.transaction():
            result=self.request(core,caller,chat,proposal,request_id)
            if result['receipt'] is None and not result['withdrawn']:
                project=core.conversation_project(caller.actor,chat)
                core._event(project,'chat_delivery.withdrawn',digest([caller.actor,chat,proposal,request_id]));result['withdrawn']=True
            return result

    def control(self,core,caller,chat,proposal,approval_id=None):
        with core.transaction():
            status=self.status(core,caller,chat,proposal)
            if status is None:raise Conflict('No approved source delivery')
            if approval_id is None:core.cancel(caller.actor,status['task_id'])
            elif status['approval_id']!=approval_id or not isinstance(approval_id,str) or not ID.fullmatch(approval_id):raise Conflict('Review the pending source-write approval')
            else:core.decide(caller.actor,approval_id,True)
            return self.status(core,caller,chat,proposal)
