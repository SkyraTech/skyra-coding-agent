"""Owner-reviewed failure investigation within an existing goal allowance."""
import hashlib
from jarvis_core import Conflict,Denied
from .canonical import encode
from jarvis_runtime.responses import parse_object
from skyra_file_skills import LocalFiles
from .goal_runs import ID,ROUNDS,digest,start_record,round_records
from .workspaces import _directory

class NonCodeFailure(Conflict):
    """Cancelled, incomplete or infrastructure checks need human reconciliation."""


class GoalFollowup:
    def __init__(self,manager):self.manager=manager

    def evidence(self,core,actor,chat,run,*,code_failure_only=False):
        start=self.manager._validate(core,actor,chat,run);status=self.manager.status(core,actor,chat,run)
        rounds=round_records(core,chat,run)
        if status['state']!='waiting_change_review' or len(rounds)>=ROUNDS or len(status['proposal_ids'])!=1:raise Conflict('No remaining failure investigation allowance')
        proposal=status['proposal_ids'][0]
        if status['verification'][0]['state']!='failed':raise Conflict('A confirmed terminal verification failure is required')
        callback=getattr(self.manager.runtime,'verification_observer',None)
        if not callable(callback):raise Conflict('Verification observer unavailable')
        proof=callback(core,actor,chat,proposal)
        if proof.get('integrity_confirmed') is not True or proof.get('state')!='failed' or proof.get('run_state')!='failed' or proof.get('source_delivery')!='not_requested' or proof.get('control') is not None or proof.get('approval') is not None or not proof.get('checks') or not all(c.get('cleanup_confirmed') is True for c in proof['checks']):raise Conflict('Failed execution needs reconciliation first')
        if code_failure_only and (proof['checks'][-1].get('phase')!='after' or type(proof['checks'][-1].get('exit_code')) is not int or proof['checks'][-1]['exit_code']==0):raise NonCodeFailure('Automatic correction requires a confirmed failing after-change test')
        row=core.db.execute("""SELECT content FROM messages WHERE conversation=? AND role='tool'
            AND CASE WHEN json_valid(content) THEN json_extract(content,'$.kind')='coding.investigation_result'
            AND json_extract(content,'$.action')='change' AND json_extract(content,'$.result.proposal_id')=? ELSE 0 END ORDER BY id DESC LIMIT 1""",(chat,proposal)).fetchone()
        change=parse_object(row['content'],16000)['result']
        binding=core.db.execute('SELECT directory FROM coding_workspaces WHERE project=?',(start['plan']['project'],)).fetchone()
        root,_=_directory(binding['directory'])
        if hashlib.sha256(LocalFiles(root).read_bytes(change['path'])).hexdigest()!=change['source_sha256']:raise Conflict('Project source changed since the failed proposal')
        # The existing observer supplies allowlisted diagnostics; raw output is never copied.
        checks=[{key:c[key] for key in ('phase','passed','exit_code','cleanup_confirmed','diagnostics') if key in c} for c in proof['checks']]
        evidence={'proposal_id':proposal,'verification_run_id':proof['run_id'],'assignment_id':proof['assignment_id'],
                  'path':change['path'],'source_sha256':change['source_sha256'],'before':change['before'],'failed_replacement':change['after'],
                  'checks':checks,'source_delivery':'not_requested','acceptance_state':'unverified'}
        if len(encode(evidence).encode())>12000:raise Conflict('Failure context exceeds allowance')
        return evidence

    def review(self,core,caller,chat,run):
        self.manager._owner(core,caller,chat);evidence=self.evidence(core,caller.actor,chat,run)
        rounds=round_records(core,chat,run)
        plan={'chat':chat,'project':core.conversation_project(caller.actor,chat),'run_id':run,'proposal_id':evidence['proposal_id'],
              'evidence_sha256':digest(evidence),'next_round':len(rounds)+1,'remaining_rounds':ROUNDS-len(rounds),
              'maximum_model_calls':4*(ROUNDS-len(rounds)),'source_writes':False,'acceptance_state':'unverified'}
        return {'sha256':digest([caller.token_sha256,plan]),'plan':plan}

    def lookup(self,core,caller,chat,run,request):
        project=self.manager._owner(core,caller,chat);start_record(core,caller.actor,chat,run)
        if not isinstance(request,str) or not ID.fullmatch(request):raise ValueError('Invalid failure-followup intent')
        row=core.db.execute("SELECT content FROM messages WHERE conversation=? AND role='tool' AND request_id=?",(chat,'goal-followup-intent:'+run+':'+request)).fetchone()
        if row:
            saved=parse_object(row['content'],16000)
            if saved.get('kind')!='coding.goal_followup' or saved.get('run_id')!=run or saved.get('request_id')!=request:raise Conflict('Continuation receipt changed')
            return {'state':'accepted','request_id':request,'receipt':self.manager.status(core,caller.actor,chat,run)}
        withdrawn=core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='goal.followup_withdrawn' AND subject=?",(project,digest([caller.actor,chat,run,request]))).fetchone()
        return {'state':'withdrawn' if withdrawn else 'not_observed','request_id':request,'receipt':None}

    def withdraw(self,core,caller,chat,run,request_id):
        with core.transaction():
            result=self.lookup(core,caller,chat,run,request_id)
            if result['state']=='accepted':raise Conflict('Use Stop for an accepted continuation')
            if result['state']!='withdrawn':core._event(core.conversation_project(caller.actor,chat),'goal.followup_withdrawn',digest([caller.actor,chat,run,request_id]))
        return self.lookup(core,caller,chat,run,request_id)

    def confirm(self,core,caller,chat,run,expected_sha256,request_id,allow_model_calls):
        if allow_model_calls is not True:raise Denied('Owner continuation consent required')
        with core.transaction():
            previous=self.lookup(core,caller,chat,run,request_id)
            if previous['state']=='withdrawn':raise Conflict('Continuation intent withdrawn')
            if previous['state']=='accepted':
                row=core.db.execute("SELECT content FROM messages WHERE conversation=? AND role='tool' AND request_id=?",(chat,'goal-followup-intent:'+run+':'+request_id)).fetchone()
                if parse_object(row['content'],16000)['review_sha256']!=expected_sha256:raise Conflict('Continuation intent changed')
                return previous['receipt']
            review=self.review(core,caller,chat,run)
            if review['sha256']!=expected_sha256:raise Conflict('Review current failure evidence')
            evidence=self.evidence(core,caller.actor,chat,run);index=review['plan']['next_round']
            self._reserve(core,caller.actor,chat,run,request_id,expected_sha256,evidence,index)
        self.manager.advance(caller.actor,chat,run)
        return self.manager.status(core,caller.actor,chat,run)

    def _reserve(self,core,actor,chat,run,request_id,review_sha256,evidence,index,authorization=None):
        if not 2<=index<=ROUNDS or len(round_records(core,chat,run))!=index-1:raise Conflict('Failure round changed')
        if core.db.execute("SELECT 1 FROM messages WHERE conversation=? AND role='tool' AND request_id=?",(chat,'goal-followup:'+run+':'+evidence['proposal_id'])).fetchone():raise Conflict('Failure already has a continuation')
        record={'kind':'coding.goal_followup','run_id':run,'request_id':request_id,'review_sha256':review_sha256,'evidence':evidence}
        if authorization is not None:record['authorization']=authorization
        core.append_message(actor,chat,'tool',encode(record),'goal-followup-intent:'+run+':'+request_id)
        core.append_message(actor,chat,'tool',encode({'kind':'coding.goal_followup_reserved','run_id':run,'request_id':request_id}),'goal-followup:'+run+':'+evidence['proposal_id'])
        core.append_message(actor,chat,'tool',encode({'kind':'coding.goal_round_reserved','run_id':run,'round':index,'request_id':f'goal-turn:{run}:{index}','followup':record}),f'goal-round:{run}:{index}')


def validate(core,actor,chat,record,callback):
    if not isinstance(record,dict) or record.get('kind')!='coding.goal_followup':raise Conflict('Invalid failure continuation')
    run=record['run_id'];start_record(core,actor,chat,run)
    row=core.db.execute("SELECT content FROM messages WHERE conversation=? AND role='tool' AND request_id=?",(chat,'goal-followup-intent:'+run+':'+record['request_id'])).fetchone()
    if row is None or parse_object(row['content'],16000)!=record:raise Conflict('Failure continuation changed')
    if 'authorization' in record:
        from .goal_failure_policy import validate as policy_validate
        policy_validate(core,actor,chat,run,record['authorization'])
    binding=core.db.execute('SELECT directory FROM coding_workspaces WHERE project=?',(core.conversation_project(actor,chat),)).fetchone()
    root,_=_directory(binding['directory']);evidence=record['evidence']
    if hashlib.sha256(LocalFiles(root).read_bytes(evidence['path'])).hexdigest()!=evidence['source_sha256']:raise Conflict('Follow-up source changed')
    if not callable(callback):raise Conflict('Verification observer unavailable')
    proof=callback(core,actor,chat,evidence['proposal_id'])
    checks=[{key:c[key] for key in ('phase','passed','exit_code','cleanup_confirmed','diagnostics') if key in c} for c in proof['checks']]
    if proof['state']!='failed' or proof['integrity_confirmed'] is not True or proof['source_delivery']!='not_requested' or proof['run_id']!=evidence['verification_run_id'] or proof['assignment_id']!=evidence['assignment_id'] or checks!=evidence['checks']:raise Conflict('Failure evidence changed')
