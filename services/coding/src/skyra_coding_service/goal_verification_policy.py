"""Owner-granted correction checks through the existing private-snapshot workflow."""
from dataclasses import dataclass,asdict
import json
from typing import ClassVar
from jarvis_core import Conflict,Denied
from .canonical import encode
from jarvis_runtime.responses import parse_object
from .goal_runs import ID,ROUNDS,digest,start_record,round_records,control_record


@dataclass(frozen=True)
class VerificationAuthority:
    actor:str
    reference:dict
    role:ClassVar[str]='goal_verification_policy'

    @property
    def fingerprint(self):return self.reference['sha256']


def load(core,actor,chat,run):
    start=start_record(core,actor,chat,run)
    row=core.db.execute("SELECT content FROM messages WHERE conversation=? AND role='tool' AND request_id=?",(chat,'goal-verification-policy:'+run)).fetchone()
    if row is None:return None
    value=parse_object(row['content'],16000);plan=value.get('plan')
    if not isinstance(plan,dict) or value.get('kind')!='coding.goal_verification_policy' or value.get('owner')!=actor or not isinstance(value.get('request_id'),str) or not ID.fullmatch(value['request_id']) or plan.get('run_id')!=run or plan.get('chat')!=chat or plan.get('project')!=start['plan']['project'] or plan.get('start_sha256')!=digest(start) or plan.get('deadline')!=start['deadline'] or plan.get('scope')!='automatic_correction_verification' or plan.get('source_writes') is not False or plan.get('additional_model_calls')!=0 or plan.get('maximum_steps_per_proposal')!=4 or plan.get('native_execution') is not True:raise Conflict('Verification policy changed')
    if type(plan.get('parent_round')) is not int or not 1<=plan['parent_round']<ROUNDS or plan.get('maximum_proposals')!=ROUNDS-plan['parent_round']:raise Conflict('Verification budget changed')
    return value


def revocation(core,chat,run):
    row=core.db.execute("SELECT content FROM messages WHERE conversation=? AND role='tool' AND request_id=?",(chat,'goal-verification-revoke:'+run)).fetchone()
    if row is None:return None
    value=parse_object(row['content'],2000)
    if value.get('kind')!='coding.goal_verification_policy_revoked' or value.get('run_id')!=run or not isinstance(value.get('request_id'),str) or not ID.fullmatch(value['request_id']):raise Conflict('Verification revocation changed')
    return value


def projection(core,actor,chat,run):
    value=load(core,actor,chat,run)
    if value is None:return None
    stopped=revocation(core,chat,run)
    return {'request_id':value['request_id'],'revocation_request_id':stopped['request_id'] if stopped else None,
            'state':'revoked' if stopped else 'expired' if core.clock()>=value['plan']['deadline'] else 'enabled',
            'scope':'automatic_correction_verification','native_execution':True,'source_writes':False,'additional_model_calls':0,
            'maximum_proposals':value['plan']['maximum_proposals'],'maximum_steps_per_proposal':4}


def validate(worker,core,actor,chat,proposal,reference):
    if getattr(worker,'POLICY_PROTOCOL',None)!='goal-verification-v1':raise Conflict('Policy-aware reviewed worker required')
    if not isinstance(reference,dict) or set(reference)!={'kind','run_id','request_id','sha256'} or reference['kind']!='owner_verification_policy':raise Denied('Verification policy reference required')
    run=reference['run_id'];saved=load(core,actor,chat,run)
    if saved is None or reference['request_id']!=saved['request_id'] or reference['sha256']!=digest(saved) or revocation(core,chat,run) or core.clock()>=saved['plan']['deadline']:raise Conflict('Verification policy is inactive')
    control=control_record(core,chat,run)
    if control and control['action'] in {'pause','stop'}:raise Conflict('Goal is paused or stopped')
    from .goal_outcome import record as outcome
    if outcome(core,actor,chat,run):raise Conflict('Goal already accepted')
    from .proposal_review import ProposalReview
    service=ProposalReview(worker);project,_,p,root=service._owned_proposal(core,actor,chat,proposal)
    turn=core.model_turn(actor,p['turn_id']);context=turn['context'].get('goal_run',{})
    rounds=round_records(core,chat,run);round=next((r for r in rounds if r['turn_id']==turn['id']),None)
    plan=saved['plan'];start=start_record(core,actor,chat,run)
    if digest(service.observe(core,actor,chat,plan['parent_proposal']))!=plan['parent_proof_sha256']:raise Conflict('Parent verification evidence changed')
    if round is None or not plan['parent_round']<round['round']<=ROUNDS or context.get('run_id')!=run or context.get('start_sha256')!=digest(start) or context.get('failure_followup')!=round.get('followup') or not round.get('followup'):raise Conflict('Proposal is not a goal correction')
    parent=round['followup']['evidence']['proposal_id']
    if parent!=plan['parent_proposal']:
        prior=service._receipt(core,chat,parent)
        if prior is None or prior.get('authorization')!=reference:raise Conflict('Correction chain changed')
    policy=core._owned(actor,project)
    if policy['mode']!='full' or policy['version']!=plan['policy_version'] or plan['resource'] not in json.loads(policy['resources']):raise Conflict('Native workspace permissions changed')
    from skyra_coding.toolchains import executable_digest
    workspace=worker.workspaces.get((project,plan['resource']));profile=worker.profile(project,plan['resource'],plan['profile'])
    if workspace is None or digest(str(workspace.directory))!=plan['workspace_sha256'] or digest(workspace.original_hashes)!=plan['baseline_sha256'] or digest(asdict(profile))!=plan['profile_sha256'] or executable_digest(profile.argv[0])!=plan['executable_sha256'] or not worker.capabilities()['execution_available']:raise Conflict('Native verification configuration changed')
    if any(workspace.read(path)['sha256']!=workspace.original_hashes[path] for path in profile.protected_paths):raise Conflict('Protected tests changed')
    worker.delivery.check_source(root,workspace.original_hashes)
    return saved


class GoalVerificationPolicy:
    def __init__(self,manager):self.manager=manager
    def service(self):
        service=getattr(self.manager.runtime,'verification_service',None)
        if service is None or getattr(service.worker,'POLICY_PROTOCOL',None)!='goal-verification-v1':raise Conflict('Policy-aware registered worker unavailable')
        return service
    def review(self,core,caller,chat,run):
        self.manager._owner(core,caller,chat);start=self.manager._validate(core,caller.actor,chat,run)
        status=self.manager.status(core,caller.actor,chat,run);rounds=round_records(core,chat,run)
        if load(core,caller.actor,chat,run) or status['state'] not in {'running','ready_to_continue','waiting_change_review'} or core.clock()>=start['deadline']:raise Conflict('Verification policy unavailable')
        parent=status['proposal_ids'][0] if len(status['proposal_ids'])==1 and status['verification'][0]['state']=='failed' else rounds[-1].get('followup',{}).get('evidence',{}).get('proposal_id') if rounds else None
        service=self.service();proof=service.observe(core,caller.actor,chat,parent)
        if proof is None or proof['state']!='failed' or not proof['integrity_confirmed'] or proof['source_delivery']!='not_requested' or not proof['checks'] or not all(c['cleanup_confirmed'] for c in proof['checks']):raise Conflict('Confirmed failed verification required')
        project,_,p,root=service._owned_proposal(core,caller.actor,chat,parent)
        origin=next((r for r in rounds if r['turn_id']==p['turn_id']),None)
        if origin is None or origin['round']>=ROUNDS:raise Conflict('No correction rounds remain')
        receipt=service._receipt(core,chat,parent);basis=receipt['plan'];policy=core._owned(caller.actor,project)
        if policy['mode']!='full' or policy['version']!=basis['policy_version'] or not service._eligible(core,caller,project):raise Denied('Full access and registered worker required')
        if basis['protected_test_count']<1:raise Conflict('Protected tests required for automatic checks')
        workspace=service.worker.workspaces[(project,basis['resource'])];service.worker.delivery.check_source(root,workspace.original_hashes)
        plan={key:basis[key] for key in ['resource','profile','profile_sha256','executable_sha256','baseline_sha256','policy_version']}
        plan.update(chat=chat,project=project,run_id=run,start_sha256=digest(start),deadline=start['deadline'],parent_proposal=parent,parent_round=origin['round'],parent_proof_sha256=digest(proof),workspace_sha256=digest(str(workspace.directory)),maximum_proposals=ROUNDS-origin['round'],maximum_steps_per_proposal=4,scope='automatic_correction_verification',native_execution=True,source_writes=False,additional_model_calls=0)
        return {'sha256':digest([caller.token_sha256,plan]),'plan':plan}
    def lookup(self,core,caller,chat,run,request_id):
        project=self.manager._owner(core,caller,chat);start_record(core,caller.actor,chat,run)
        if not isinstance(request_id,str) or not ID.fullmatch(request_id):raise ValueError('Stable verification-policy intent required')
        saved=load(core,caller.actor,chat,run);stopped=revocation(core,chat,run)
        if any(v and v['request_id']==request_id for v in [saved,stopped]):return {'state':'accepted','request_id':request_id,'receipt':self.manager.status(core,caller.actor,chat,run)}
        withdrawn=core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='goal.verification_policy_withdrawn' AND subject=?",(project,digest([caller.actor,chat,run,request_id]))).fetchone()
        return {'state':'withdrawn' if withdrawn else 'not_observed','request_id':request_id,'receipt':None}
    def withdraw(self,core,caller,chat,run,request_id):
        with core.transaction():
            value=self.lookup(core,caller,chat,run,request_id)
            if value['state']=='accepted':raise Conflict('Accepted policy cannot be withdrawn')
            if value['state']!='withdrawn':core._event(core.conversation_project(caller.actor,chat),'goal.verification_policy_withdrawn',digest([caller.actor,chat,run,request_id]))
        return self.lookup(core,caller,chat,run,request_id)
    def confirm(self,core,caller,chat,run,expected_sha256,request_id,allow_native_execution):
        if allow_native_execution is not True:raise Denied('Explicit native execution consent required')
        with core.transaction():
            previous=self.lookup(core,caller,chat,run,request_id)
            if previous['state']=='withdrawn':raise Conflict('Policy intent withdrawn')
            saved=load(core,caller.actor,chat,run)
            if saved:
                if saved['request_id']!=request_id or saved['review_sha256']!=expected_sha256:raise Conflict('Policy intent changed')
                return previous['receipt']
            reviewed=self.review(core,caller,chat,run)
            if reviewed['sha256']!=expected_sha256:raise Conflict('Review current native verification scope')
            core.append_message(caller.actor,chat,'tool',encode({'kind':'coding.goal_verification_policy','run_id':run,'owner':caller.actor,'request_id':request_id,'review_sha256':expected_sha256,'plan':reviewed['plan']}),'goal-verification-policy:'+run)
        return self.manager.status(core,caller.actor,chat,run)
    def revoke(self,core,caller,chat,run,request_id):
        with core.transaction():
            previous=self.lookup(core,caller,chat,run,request_id)
            if previous['state']=='withdrawn' or load(core,caller.actor,chat,run) is None:raise Conflict('No active revocation intent')
            prior=revocation(core,chat,run)
            if prior and prior['request_id']!=request_id:raise Conflict('Policy already revoked')
            if not prior:
                if previous['state']=='accepted':raise Conflict('Intent already used')
                core.append_message(caller.actor,chat,'tool',encode({'kind':'coding.goal_verification_policy_revoked','run_id':run,'request_id':request_id}),'goal-verification-revoke:'+run)
        return self.manager.status(core,caller.actor,chat,run)
    def advance(self,core,actor,chat,run,*,dispatch_allowed=None):
        if dispatch_allowed is not None and not dispatch_allowed():return None
        saved=load(core,actor,chat,run)
        if saved is None or revocation(core,chat,run) or core.clock()>=saved['plan']['deadline']:return None
        service=self.service();status=self.manager.status(core,actor,chat,run)
        if status['state']!='waiting_change_review' or len(status['proposal_ids'])!=1 or status['verification'][0]['state']!='not_requested':return None
        proposal=status['proposal_ids'][0];reference={'kind':'owner_verification_policy','run_id':run,'request_id':saved['request_id'],'sha256':digest(saved)}
        authority=VerificationAuthority(actor,reference);review=service.review(core,authority,chat,proposal)
        if not review['available']:return None
        if review['plan']['resource']!=saved['plan']['resource'] or review['plan']['profile_sha256']!=saved['plan']['profile_sha256'] or review['plan']['baseline_sha256']!=saved['plan']['baseline_sha256'] or review['plan'].get('baseline_delivery_task_id'):raise Conflict('Verification plan exceeds policy')
        if dispatch_allowed is not None and not dispatch_allowed():return None
        return service.confirm(core,authority,chat,proposal,review['sha256'],digest(['policy-verification',run,proposal,saved['request_id']])[:32],True)
