"""Owner-scoped automatic failure investigation; never an execution/write grant."""
from jarvis_core import Conflict,Denied
from .canonical import encode
from jarvis_runtime.responses import parse_object
from .goal_runs import ID,ROUNDS,digest,start_record,round_records


def load(core,actor,chat,run):
    start=start_record(core,actor,chat,run)
    row=core.db.execute("SELECT content FROM messages WHERE conversation=? AND role='tool' AND request_id=?",(chat,'goal-failure-policy:'+run)).fetchone()
    if row is None:return None
    saved=parse_object(row['content'],16000);plan=saved.get('plan')
    if not isinstance(plan,dict) or saved.get('kind')!='coding.goal_failure_policy' or saved.get('owner')!=actor or not isinstance(saved.get('request_id'),str) or not ID.fullmatch(saved['request_id']) or plan.get('run_id')!=run or plan.get('chat')!=chat or plan.get('project')!=start['plan']['project'] or plan.get('start_sha256')!=digest(start) or plan.get('scope')!='automatic_failure_investigation' or plan.get('source_writes') is not False or plan.get('native_execution') is not False or plan.get('additional_model_calls')!=0 or plan.get('deadline')!=start['deadline']:raise Conflict('Failure policy changed')
    if plan.get('model')!=start['plan']['model'] or type(plan.get('remaining_rounds')) is not int or not 1<=plan['remaining_rounds']<ROUNDS or plan.get('maximum_remaining_model_calls')!=4*plan['remaining_rounds']:raise Conflict('Failure policy allowance changed')
    return saved


def revoked(core,chat,run):
    row=core.db.execute("SELECT content FROM messages WHERE conversation=? AND role='tool' AND request_id=?",(chat,'goal-failure-policy-revoke:'+run)).fetchone()
    if row is None:return None
    value=parse_object(row['content'],2000)
    if value.get('kind')!='coding.goal_failure_policy_revoked' or value.get('run_id')!=run or not isinstance(value.get('request_id'),str) or not ID.fullmatch(value['request_id']):raise Conflict('Policy revocation changed')
    return value


def projection(core,actor,chat,run):
    saved=load(core,actor,chat,run)
    if saved is None:return None
    stopped=revoked(core,chat,run)
    return {'request_id':saved['request_id'],'state':'revoked' if stopped else 'expired' if core.clock()>=saved['plan']['deadline'] else 'enabled',
            'revocation_request_id':stopped['request_id'] if stopped else None,'scope':'automatic_failure_investigation',
            'additional_model_calls':0,'source_writes':False,'native_execution':False}


def validate(core,actor,chat,run,authorization):
    saved=load(core,actor,chat,run)
    if saved is None or authorization!={'kind':'owner_failure_policy','request_id':saved['request_id'],'sha256':digest(saved)} or revoked(core,chat,run) or core.clock()>=saved['plan']['deadline']:raise Conflict('Automatic failure policy is not active')


class GoalFailurePolicy:
    def __init__(self,manager):self.manager=manager

    def review(self,core,caller,chat,run):
        self.manager._owner(core,caller,chat)
        start=self.manager._validate(core,caller.actor,chat,run);status=self.manager.status(core,caller.actor,chat,run)
        if load(core,caller.actor,chat,run) or status['state'] not in {'running','ready_to_continue','waiting_change_review'} or status['rounds_reserved']>=ROUNDS or core.clock()>=start['deadline']:raise Conflict('No remaining failure policy allowance')
        plan={'chat':chat,'project':status['project'],'run_id':run,'start_sha256':digest(start),'deadline':start['deadline'],
              'model':start['plan']['model'],'remaining_rounds':ROUNDS-status['rounds_reserved'],'maximum_remaining_model_calls':4*(ROUNDS-status['rounds_reserved']),
              'scope':'automatic_failure_investigation','additional_model_calls':0,'native_execution':False,'source_writes':False}
        return {'sha256':digest([caller.token_sha256,plan]),'plan':plan}

    def lookup(self,core,caller,chat,run,request_id):
        project=self.manager._owner(core,caller,chat);start_record(core,caller.actor,chat,run)
        if not isinstance(request_id,str) or not ID.fullmatch(request_id):raise ValueError('Stable policy intent required')
        saved=load(core,caller.actor,chat,run);stopped=revoked(core,chat,run)
        if any(value and value['request_id']==request_id for value in [saved,stopped]):return {'state':'accepted','request_id':request_id,'receipt':self.manager.status(core,caller.actor,chat,run)}
        withdrawn=core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='goal.failure_policy_withdrawn' AND subject=?",(project,digest([caller.actor,chat,run,request_id]))).fetchone()
        return {'state':'withdrawn' if withdrawn else 'not_observed','request_id':request_id,'receipt':None}

    def withdraw(self,core,caller,chat,run,request_id):
        with core.transaction():
            value=self.lookup(core,caller,chat,run,request_id)
            if value['state']=='accepted':raise Conflict('Accepted policy intent cannot be withdrawn')
            if value['state']!='withdrawn':core._event(core.conversation_project(caller.actor,chat),'goal.failure_policy_withdrawn',digest([caller.actor,chat,run,request_id]))
        return self.lookup(core,caller,chat,run,request_id)

    def confirm(self,core,caller,chat,run,expected_sha256,request_id,allow_model_calls):
        if allow_model_calls is not True:raise Denied('Owner policy consent required')
        with core.transaction():
            previous=self.lookup(core,caller,chat,run,request_id)
            if previous['state']=='withdrawn':raise Conflict('Policy intent withdrawn')
            saved=load(core,caller.actor,chat,run)
            if saved:
                if saved['request_id']!=request_id or saved['review_sha256']!=expected_sha256:raise Conflict('Policy intent changed')
                return previous['receipt']
            review=self.review(core,caller,chat,run)
            if review['sha256']!=expected_sha256:raise Conflict('Review current remaining allowance')
            core.append_message(caller.actor,chat,'tool',encode({'kind':'coding.goal_failure_policy','run_id':run,'owner':caller.actor,'request_id':request_id,'review_sha256':expected_sha256,'plan':review['plan']}),'goal-failure-policy:'+run)
        return self.manager.status(core,caller.actor,chat,run)

    def revoke(self,core,caller,chat,run,request_id):
        with core.transaction():
            previous=self.lookup(core,caller,chat,run,request_id)
            if previous['state']=='withdrawn':raise Conflict('Policy intent withdrawn')
            if load(core,caller.actor,chat,run) is None:raise Conflict('No policy to revoke')
            prior=revoked(core,chat,run)
            if prior:
                if prior['request_id']!=request_id:raise Conflict('Policy already revoked')
            else:
                if previous['state']=='accepted':raise Conflict('Policy intent already used')
                core.append_message(caller.actor,chat,'tool',encode({'kind':'coding.goal_failure_policy_revoked','run_id':run,'request_id':request_id}),'goal-failure-policy-revoke:'+run)
        return self.manager.status(core,caller.actor,chat,run)

    def advance(self,core,actor,chat,run,*,dispatch_allowed=None):
        from .goal_followup import GoalFollowup,NonCodeFailure
        with core.transaction():
            saved=load(core,actor,chat,run)
            if saved is None or revoked(core,chat,run) or core.clock()>=saved['plan']['deadline'] or dispatch_allowed is not None and not dispatch_allowed():return None
            authorization={'kind':'owner_failure_policy','request_id':saved['request_id'],'sha256':digest(saved)}
            validate(core,actor,chat,run,authorization)
            service=GoalFollowup(self.manager)
            try:evidence=service.evidence(core,actor,chat,run,code_failure_only=True)
            except NonCodeFailure:return None
            request_id=digest(['automatic-failure',run,saved['request_id'],evidence['proposal_id']])[:32]
            service._reserve(core,actor,chat,run,request_id,digest([authorization,evidence]),evidence,len(round_records(core,chat,run))+1,authorization)
        return self.manager.advance(actor,chat,run,dispatch_allowed=dispatch_allowed)
