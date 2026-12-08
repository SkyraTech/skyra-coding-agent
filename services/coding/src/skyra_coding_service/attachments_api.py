"""Controller-only bounded upload API; no arbitrary filesystem paths."""
from contextlib import closing
import sqlite3
from fastapi import HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field
from jarvis_core import Core, Denied, Conflict
from .errors import Denied as CodingDenied, Conflict as CodingConflict
from .attachments import AttachmentStore
from .attachment_cleanup import AttachmentCleanup

class Begin(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    name:str=Field(min_length=1,max_length=160)
    size:int=Field(ge=1,le=1048576)
    sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    request_id:str=Field(pattern=r'^[a-f0-9]{32}$')

class Chunk(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    offset:int=Field(ge=0,le=1048576)
    data:str=Field(min_length=1,max_length=43692)

class CleanupPreview(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    after:str=Field(default='',max_length=32,pattern=r'^(?:[a-f0-9]{32})?$')

class CleanupApply(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    before:float=Field(ge=0,allow_inf_nan=False)
    ids:list[str]=Field(min_length=1,max_length=20)
    sha256:str=Field(pattern=r'^[a-f0-9]{64}$')

def install_attachments(app,database):
    def run(request,conversation,operation,envelope=True):
        caller=getattr(request.state,'principal',None)
        if caller is None or caller.role!='controller':raise HTTPException(403,'Controller required')
        try:
            with closing(Core(database)) as core:
                core.conversation_project(caller.actor,conversation)
                result=operation(AttachmentStore(core),caller.actor)
                return {'attachment':result} if envelope else result
        except (CodingDenied, Denied):raise HTTPException(403,'Attachment unavailable') from None
        except (CodingConflict, Conflict):raise HTTPException(409,'Attachment state changed; reconcile the original upload') from None
        except ValueError:raise HTTPException(400,'Invalid or unsupported attachment') from None
        except (OSError,sqlite3.Error):raise HTTPException(503,'Local attachment storage unavailable; original upload is preserved') from None

    @app.get('/v1/conversations/{conversation}/attachments')
    def catalog(conversation:str,request:Request,before:int=Query(0,ge=0,le=9007199254740991),limit:int=Query(20,ge=1,le=50)):
        return run(request,conversation,lambda store,actor:store.catalog(actor,conversation,before,limit),False)

    @app.get('/v1/conversations/{conversation}/attachments/{attachment}/content')
    def content(conversation:str,attachment:str,request:Request,offset:int=Query(0,ge=0,le=1048576),limit:int=Query(32768,ge=1,le=32768)):
        return run(request,conversation,lambda store,actor:store.content_chunk(actor,conversation,attachment,offset,limit),False)

    @app.post('/v1/conversations/{conversation}/attachments')
    def begin(conversation:str,body:Begin,request:Request):
        return run(request,conversation,lambda store,actor:store.begin(actor,conversation,body.name,body.size,body.sha256,body.request_id))

    @app.post('/v1/conversations/{conversation}/attachments/cleanup-preview')
    def cleanup_preview(conversation:str,body:CleanupPreview,request:Request):
        return run(request,conversation,lambda store,actor:AttachmentCleanup(store.core).preview(actor,conversation,body.after),False)

    @app.post('/v1/conversations/{conversation}/attachments/cleanup')
    def cleanup(conversation:str,body:CleanupApply,request:Request):
        return run(request,conversation,lambda store,actor:AttachmentCleanup(store.core).apply(actor,conversation,body.before,body.ids,body.sha256),False)

    @app.get('/v1/conversations/{conversation}/attachments/{attachment}')
    def get(conversation:str,attachment:str,request:Request):
        return run(request,conversation,lambda store,actor:store.get(actor,conversation,attachment))

    @app.post('/v1/conversations/{conversation}/attachments/{attachment}/chunks')
    def chunk(conversation:str,attachment:str,body:Chunk,request:Request):
        return run(request,conversation,lambda store,actor:store.chunk(actor,conversation,attachment,body.offset,body.data))

    @app.post('/v1/conversations/{conversation}/attachments/{attachment}/remove')
    def remove(conversation:str,attachment:str,request:Request):
        return run(request,conversation,lambda store,actor:store.remove(actor,conversation,attachment))
