"""Controller-only bounded goal controls. GET requests never dispatch work."""
from contextlib import closing
import sqlite3
from typing import Literal
from fastapi import HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field
from jarvis_core import Core,Denied,Conflict
from .errors import Denied as CodingDenied, Conflict as CodingConflict
from .goal_runs import GoalRuns


def install_goal_routes(app,database,runtime,dispatcher):
    manager=GoalRuns(database,runtime,dispatcher)
    from .goal_followup import GoalFollowup
    followup=GoalFollowup(manager)
    from .goal_outcome import GoalOutcome
    outcome=GoalOutcome(manager)
    from .goal_failure_policy import GoalFailurePolicy
    policy=GoalFailurePolicy(manager)
    from .goal_verification_policy import GoalVerificationPolicy
    native_policy=GoalVerificationPolicy(manager)
    dispatcher.on_terminal=manager.completed

    class Review(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        provider:str|None=Field(default=None,pattern='^catalogue_[a-zA-Z0-9_-]{1,100}$')
    class Confirm(Review):
        expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
        request_id:str=Field(pattern='^[a-f0-9]{32}$')
        allow_model_calls:bool
    class Intent(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        request_id:str=Field(pattern='^[a-f0-9]{32}$')
    class Control(Intent):
        action:Literal['pause','resume','stop']
    class Followup(Intent):
        expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
        allow_model_calls:bool
    class Outcome(Intent):
        expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
        criterion_ids:list[str]=Field(min_length=1,max_length=8)
        acknowledge_acceptance:bool
    class NativePolicy(Intent):
        expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
        allow_native_execution:bool

    def invoke(request,operation):
        caller=getattr(request.state,'principal',None)
        if caller is None or caller.role!='controller':raise HTTPException(403,'Owner goal control required')
        try:
            with closing(Core(database)) as core:return operation(core,caller)
        except (CodingDenied, Denied):raise HTTPException(403,'Goal unavailable') from None
        except (CodingConflict, Conflict):raise HTTPException(409,'Goal context or execution state changed') from None
        except (ValueError,KeyError,TypeError):raise HTTPException(400,'Invalid goal operation') from None
        except (OSError,sqlite3.Error):raise HTTPException(503,'Local goal storage unavailable') from None

    @app.get('/v1/conversations/{chat}/goals')
    def listing(chat:str,request:Request):return invoke(request,lambda core,caller:manager.listing(core,caller,chat))
    @app.post('/v1/conversations/{chat}/goals/{goal}/review')
    def review(chat:str,goal:str,body:Review,request:Request):return invoke(request,lambda core,caller:manager.review(core,caller,chat,goal,body.provider))
    @app.post('/v1/conversations/{chat}/goals/{goal}/confirm',status_code=201)
    def confirm(chat:str,goal:str,body:Confirm,request:Request):return invoke(request,lambda core,caller:manager.confirm(core,caller,chat,goal,**body.model_dump()))
    @app.get('/v1/conversations/{chat}/goals/{goal}/requests/{intent}')
    def lookup(chat:str,goal:str,intent:str,request:Request):return invoke(request,lambda core,caller:manager.request(core,caller,chat,goal,intent))
    @app.post('/v1/conversations/{chat}/goals/{goal}/withdraw')
    def withdraw(chat:str,goal:str,body:Intent,request:Request):return invoke(request,lambda core,caller:manager.withdraw(core,caller,chat,goal,body.request_id))
    @app.get('/v1/conversations/{chat}/goal-runs/{run}')
    def status(chat:str,run:str,request:Request):return invoke(request,lambda core,caller:manager.status(core,caller.actor,chat,run))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/control')
    def control(chat:str,run:str,body:Control,request:Request):return invoke(request,lambda core,caller:manager.control(core,caller,chat,run,body.action,body.request_id))
    @app.get('/v1/conversations/{chat}/goal-runs/{run}/followup')
    def failure_review(chat:str,run:str,request:Request):return invoke(request,lambda core,caller:followup.review(core,caller,chat,run))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/followup/confirm',status_code=201)
    def failure_confirm(chat:str,run:str,body:Followup,request:Request):return invoke(request,lambda core,caller:followup.confirm(core,caller,chat,run,**body.model_dump()))
    @app.get('/v1/conversations/{chat}/goal-runs/{run}/followup/requests/{intent}')
    def failure_lookup(chat:str,run:str,intent:str,request:Request):return invoke(request,lambda core,caller:followup.lookup(core,caller,chat,run,intent))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/followup/withdraw')
    def failure_withdraw(chat:str,run:str,body:Intent,request:Request):return invoke(request,lambda core,caller:followup.withdraw(core,caller,chat,run,body.request_id))
    @app.get('/v1/conversations/{chat}/goal-runs/{run}/outcome')
    def outcome_review(chat:str,run:str,request:Request):return invoke(request,lambda core,caller:outcome.review(core,caller,chat,run))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/outcome/confirm',status_code=201)
    def outcome_confirm(chat:str,run:str,body:Outcome,request:Request):return invoke(request,lambda core,caller:outcome.confirm(core,caller,chat,run,**body.model_dump()))
    @app.get('/v1/conversations/{chat}/goal-runs/{run}/outcome/requests/{intent}')
    def outcome_lookup(chat:str,run:str,intent:str,request:Request):return invoke(request,lambda core,caller:outcome.lookup(core,caller,chat,run,intent))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/outcome/withdraw')
    def outcome_withdraw(chat:str,run:str,body:Intent,request:Request):return invoke(request,lambda core,caller:outcome.withdraw(core,caller,chat,run,body.request_id))
    @app.get('/v1/conversations/{chat}/goal-runs/{run}/failure-policy/review')
    def policy_review(chat:str,run:str,request:Request):return invoke(request,lambda core,caller:policy.review(core,caller,chat,run))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/failure-policy/confirm',status_code=201)
    def policy_confirm(chat:str,run:str,body:Followup,request:Request):return invoke(request,lambda core,caller:policy.confirm(core,caller,chat,run,**body.model_dump()))
    @app.get('/v1/conversations/{chat}/goal-runs/{run}/failure-policy/requests/{intent}')
    def policy_lookup(chat:str,run:str,intent:str,request:Request):return invoke(request,lambda core,caller:policy.lookup(core,caller,chat,run,intent))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/failure-policy/withdraw')
    def policy_withdraw(chat:str,run:str,body:Intent,request:Request):return invoke(request,lambda core,caller:policy.withdraw(core,caller,chat,run,body.request_id))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/failure-policy/revoke')
    def policy_revoke(chat:str,run:str,body:Intent,request:Request):return invoke(request,lambda core,caller:policy.revoke(core,caller,chat,run,body.request_id))
    @app.get('/v1/conversations/{chat}/goal-runs/{run}/verification-policy/review')
    def native_policy_review(chat:str,run:str,request:Request):return invoke(request,lambda core,caller:native_policy.review(core,caller,chat,run))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/verification-policy/confirm',status_code=201)
    def native_policy_confirm(chat:str,run:str,body:NativePolicy,request:Request):return invoke(request,lambda core,caller:native_policy.confirm(core,caller,chat,run,**body.model_dump()))
    @app.get('/v1/conversations/{chat}/goal-runs/{run}/verification-policy/requests/{intent}')
    def native_policy_lookup(chat:str,run:str,intent:str,request:Request):return invoke(request,lambda core,caller:native_policy.lookup(core,caller,chat,run,intent))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/verification-policy/withdraw')
    def native_policy_withdraw(chat:str,run:str,body:Intent,request:Request):return invoke(request,lambda core,caller:native_policy.withdraw(core,caller,chat,run,body.request_id))
    @app.post('/v1/conversations/{chat}/goal-runs/{run}/verification-policy/revoke')
    def native_policy_revoke(chat:str,run:str,body:Intent,request:Request):return invoke(request,lambda core,caller:native_policy.revoke(core,caller,chat,run,body.request_id))
    return manager
