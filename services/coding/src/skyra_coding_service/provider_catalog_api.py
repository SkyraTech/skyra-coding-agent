"""Routes inherit the canonical loopback/authentication middleware."""
import hashlib
from uuid import UUID

from fastapi import HTTPException, Request
from .postgres import CatalogueConflict, DatabaseUnavailable
from .provider_catalog import ADAPTERS, CreateProvider, UpdateProvider


def install_provider_catalog(app, catalogue, vault=None, models=None):
    def owner(request):
        principal = getattr(request.state, 'principal', None)
        if principal is None or principal.role != 'controller':
            raise HTTPException(403, 'Controller access required')
        if catalogue is None:
            raise HTTPException(503, 'Provider catalogue is not configured')
        return principal.actor

    def run(operation):
        try:
            return operation()
        except CatalogueConflict:
            raise HTTPException(409, 'Provider or request changed; reload and reconcile') from None
        except DatabaseUnavailable:
            raise HTTPException(503, 'Provider catalogue is unavailable') from None

    @app.get('/v1/model-providers')
    def providers(request: Request):
        actor = owner(request)
        return run(lambda: {'schema_version': 1, 'scope_id': hashlib.sha256(actor.encode()).hexdigest(),
                            'adapters': list(ADAPTERS), 'providers': catalogue.list(actor)})

    @app.get('/v1/provider-credentials')
    def credentials(request: Request):
        actor=owner(request)
        if vault is None:raise HTTPException(503,'Credential vault is not configured')
        return run(lambda:{'schema_version':1,'credentials':vault.statuses(actor)})

    @app.get('/v1/provider-models')
    def model_list(request: Request):
        actor=owner(request)
        if models is None:raise HTTPException(503,'Model catalogue is not configured')
        return run(lambda:{'schema_version':1,'models':models.list(actor),'latency_status':'not_benchmarked','account_cost_status':'unknown'})

    @app.post('/v1/model-providers/create')
    def create(request: Request, body: CreateProvider):
        actor = owner(request)
        return run(lambda: catalogue.mutate(actor, body))

    @app.post('/v1/model-providers/{provider_id}/update')
    def update(request: Request, provider_id: UUID, body: UpdateProvider):
        actor = owner(request)
        return run(lambda: catalogue.mutate(actor, body, str(provider_id)))
