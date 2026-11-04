"""Controller-only immutable model setup; reuses canonical project ownership and approvals."""
from contextlib import closing
from uuid import UUID
from fastapi import HTTPException,Request
from .model_bindings import BindingInput,register_bindings
from .postgres import CatalogueConflict,DatabaseUnavailable


def install_model_bindings(app,store,vault,runtime,core_database,factory,chat_runtime=None):
    def owner(request,project):
        from jarvis_core import Core
        caller=getattr(request.state,'principal',None)
        if caller is None or caller.role!='controller':raise HTTPException(403,'Controller required')
        with closing(Core(core_database)) as core:core._owned(caller.actor,project)
        if store is None or vault is None:raise HTTPException(503,'Model binding storage unavailable')
        return caller.actor

    def run(operation):
        try:return operation()
        except CatalogueConflict:raise HTTPException(409,'Binding state or request changed') from None
        except (DatabaseUnavailable,ValueError):raise HTTPException(503,'Model binding unavailable; inspect current configuration') from None

    @app.get('/v1/projects/{project}/model-bindings')
    def listing(project:str,request:Request):
        actor=owner(request,project)
        def read():
            for target in (runtime,chat_runtime):
                if target is not None:register_bindings(target,store,vault,actor,factory)
            return {'schema_version':1,'project_id':project,'bindings':store.list(actor,project)}
        return run(read)

    @app.get('/v1/projects/{project}/model-binding-requests/{request_id}')
    def lookup(project:str,request_id:UUID,request:Request):
        actor=owner(request,project)
        return run(lambda:{'binding':next((b for b in store.list(actor,project) if b['request_id']==str(request_id)),None)})

    @app.post('/v1/projects/{project}/model-bindings/create')
    def create(project:str,body:BindingInput,request:Request):
        actor=owner(request,project)
        def register():
            result=store.create(actor,project,body)
            for target in (runtime,chat_runtime):
                if target is not None:register_bindings(target,store,vault,actor,factory)
            return result
        return run(register)

    @app.post('/v1/projects/{project}/model-bindings/{binding_id}/disable')
    def disable(project:str,binding_id:UUID,request:Request):
        actor=owner(request,project)
        return run(lambda:store.disable(actor,project,str(binding_id)))
