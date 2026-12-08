"""Owner-only review commands; models cannot select roots, commands or execution profiles."""
from contextlib import closing
import sqlite3
from typing import Literal
from fastapi import HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field

# Primary Coding Agent errors and models (explicit standalone imports)
from .proposal_review import ProposalReview

# Legacy Jarvis compatibility boundary (targeting solely ModuleNotFoundError for standalone decoupling)
try:
    from jarvis_core import Core, Conflict, Denied
    JarvisConflict = Conflict
    JarvisDenied = Denied
except ModuleNotFoundError as e:
    if e.name is None or (e.name != "jarvis_core" and not e.name.startswith("jarvis_core.")):
        raise
    Core = None
    from .errors import Conflict, Denied
    JarvisConflict = Conflict
    JarvisDenied = Denied
from .errors import Denied as CodingDenied, Conflict as CodingConflict

try:
    from .store.coding_store import CodingStore
except ModuleNotFoundError as e:
    if e.name is None or not e.name.endswith("coding_store"):
        raise
    CodingStore = None


def install_proposal_routes(app,database,worker,credentials=()):
    service=ProposalReview(worker,credentials)
    from .proposal_delivery import ProposalDelivery
    delivery=ProposalDelivery(service)
    from .delivery_recovery import DeliveryRecovery
    recovery=DeliveryRecovery(delivery)

    class Confirm(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
        request_id:str=Field(pattern='^[a-f0-9]{32}$')
        allow_native_execution:bool
    class Intent(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        request_id:str=Field(pattern='^[a-f0-9]{32}$')
    class Control(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        action:Literal['pause','resume','cancel']
    class Approval(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        approval_id:str=Field(pattern='^[a-f0-9]{32}$')
    class SourceConfirm(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
        request_id:str=Field(pattern='^[a-f0-9]{32}$')
        allow_source_write:bool
    class Empty(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
    class RecoveryConfirm(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        expected_sha256:str=Field(pattern='^[a-f0-9]{64}$')
        request_id:str=Field(pattern='^[a-f0-9]{32}$')
        acknowledge_observation:bool

    def run(request,chat,proposal,operation):
        caller=getattr(request.state,'principal',None)
        if caller is None or caller.role!='controller':raise HTTPException(403,'Controller review required')
        try:
            if hasattr(database, "get_coding_task") or (CodingStore is not None and isinstance(database, CodingStore)):
                return operation(database, caller)
            if Core is None:
                raise HTTPException(500, 'Legacy Core storage not available in standalone mode')
            with closing(Core(database)) as core:return operation(core,caller)
        except (CodingDenied, Denied, JarvisDenied):raise HTTPException(403,'Proposal unavailable') from None
        except (CodingConflict, Conflict, JarvisConflict):raise HTTPException(409,'Proposal, permissions or execution state changed') from None
        except ValueError:raise HTTPException(400,'Invalid proposal operation') from None
        except (OSError,sqlite3.Error):raise HTTPException(503,'Local verification storage unavailable') from None

    @app.get('/v1/conversations/{chat}/changes/{proposal}')
    def review(chat:str,proposal:str,request:Request):
        return run(request,chat,proposal,lambda core,caller:service.review(core,caller,chat,proposal))

    @app.get('/v1/conversations/{chat}/changes/{proposal}/requests/{intent}')
    def lookup(chat:str,proposal:str,intent:str,request:Request):
        return run(request,chat,proposal,lambda core,caller:service.request(core,caller,chat,proposal,intent))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/confirm',status_code=201)
    def confirm(chat:str,proposal:str,body:Confirm,request:Request):
        return run(request,chat,proposal,lambda core,caller:service.confirm(core,caller,chat,proposal,**body.model_dump()))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/withdraw')
    def withdraw(chat:str,proposal:str,body:Intent,request:Request):
        return run(request,chat,proposal,lambda core,caller:service.withdraw(core,caller,chat,proposal,body.request_id))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/control')
    def control(chat:str,proposal:str,body:Control,request:Request):
        return run(request,chat,proposal,lambda core,caller:service.control(core,caller,chat,proposal,body.action))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/approve-step')
    def approve(chat:str,proposal:str,body:Approval,request:Request):
        return run(request,chat,proposal,lambda core,caller:service.approve_step(core,caller,chat,proposal,body.approval_id))

    @app.get('/v1/conversations/{chat}/changes/{proposal}/delivery')
    def delivery_review(chat:str,proposal:str,request:Request):
        return run(request,chat,proposal,lambda core,caller:delivery.preview(core,caller,chat,proposal))

    @app.get('/v1/conversations/{chat}/changes/{proposal}/delivery/requests/{intent}')
    def delivery_request(chat:str,proposal:str,intent:str,request:Request):
        return run(request,chat,proposal,lambda core,caller:delivery.request(core,caller,chat,proposal,intent))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/delivery/confirm',status_code=201)
    def delivery_confirm(chat:str,proposal:str,body:SourceConfirm,request:Request):
        return run(request,chat,proposal,lambda core,caller:delivery.confirm(core,caller,chat,proposal,**body.model_dump()))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/delivery/withdraw')
    def delivery_withdraw(chat:str,proposal:str,body:Intent,request:Request):
        return run(request,chat,proposal,lambda core,caller:delivery.withdraw(core,caller,chat,proposal,body.request_id))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/delivery/cancel')
    def delivery_cancel(chat:str,proposal:str,body:Empty,request:Request):
        return run(request,chat,proposal,lambda core,caller:delivery.control(core,caller,chat,proposal))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/delivery/approve')
    def delivery_approve(chat:str,proposal:str,body:Approval,request:Request):
        return run(request,chat,proposal,lambda core,caller:delivery.control(core,caller,chat,proposal,body.approval_id))

    @app.get('/v1/conversations/{chat}/changes/{proposal}/delivery/recovery')
    def recovery_preview(chat:str,proposal:str,request:Request):
        return run(request,chat,proposal,lambda core,caller:recovery.preview(core,caller,chat,proposal))

    @app.get('/v1/conversations/{chat}/changes/{proposal}/delivery/recovery/requests/{intent}')
    def recovery_request(chat:str,proposal:str,intent:str,request:Request):
        return run(request,chat,proposal,lambda core,caller:recovery.request(core,caller,chat,proposal,intent))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/delivery/recovery/confirm',status_code=201)
    def recovery_confirm(chat:str,proposal:str,body:RecoveryConfirm,request:Request):
        return run(request,chat,proposal,lambda core,caller:recovery.confirm(core,caller,chat,proposal,**body.model_dump()))

    @app.post('/v1/conversations/{chat}/changes/{proposal}/delivery/recovery/withdraw')
    def recovery_withdraw(chat:str,proposal:str,body:Intent,request:Request):
        return run(request,chat,proposal,lambda core,caller:recovery.withdraw(core,caller,chat,proposal,body.request_id))
    return service
