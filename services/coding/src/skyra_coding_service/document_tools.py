"""Bounded model-facing document decisions; identity and outputs stay host-owned."""
import hashlib
from jarvis_core.store import encode
from skyra_file_skills.document_agent import DocumentJobRequest
from skyra_file_skills.document_agent.mcp_binding import DocumentBinding
from skyra_file_skills.formats.word.schema import CREATE_SCHEMA, EDIT_SCHEMA
from .document_chats import DocumentAdmissionUnavailable

SCHEMA = {'type': 'object', 'additionalProperties': False, 'properties': {
    'operation': {'type': 'string', 'enum': ['create', 'inspect', 'read', 'edit', 'convert', 'render', 'status', 'artifacts', 'reference', 'stop']},
    'job_id': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'},
    'input_path': {'type': 'string', 'minLength': 1, 'maxLength': 512},
    'source_job_id': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'},
    'source_file': {'type': 'string', 'enum': ['original.docx', 'output.docx']},
    'target': {'type': 'string', 'enum': ['md', 'json', 'pdf']},
    'reference_name': {'type': 'string', 'enum': ['content.md', 'content.json', 'document.json']},
    'offset': {'type': 'integer', 'minimum': 0, 'maximum': 2400000},
    'limit': {'type': 'integer', 'minimum': 1, 'maximum': 2000},
    'spec': {'anyOf': [CREATE_SCHEMA, EDIT_SCHEMA]}}, 'required': ['operation']}


def validate(value):
    if not isinstance(value, dict) or set(value) - set(SCHEMA['properties']):
        raise ValueError('Invalid document decision')
    operation = value.get('operation')
    if not isinstance(operation, str):
        raise ValueError('Invalid document operation')
    if operation == 'create':
        if set(value) != {'operation', 'spec'} or not isinstance(value['spec'], dict):
            raise ValueError('Invalid document creation decision')
        if len(encode(value['spec']).encode()) > 16384:
            raise ValueError('Document specification exceeds chat limit')
    elif operation in {'status', 'artifacts', 'stop', 'reference'}:
        from .attachments import ID
        allowed = {'operation', 'job_id'} | ({'reference_name', 'offset', 'limit'} if operation == 'reference' else set())
        if set(value) - allowed or not isinstance(value.get('job_id'), str) or not ID.fullmatch(value['job_id']):
            raise ValueError('Invalid document job decision')
        if operation == 'reference' and (not isinstance(value.get('reference_name'), str) or value['reference_name'] not in {'content.md', 'content.json', 'document.json'} or type(value.get('offset', 0)) is not int or not 0 <= value.get('offset', 0) <= 2400000 or type(value.get('limit', 2000)) is not int or not 1 <= value.get('limit', 2000) <= 2000):
            raise ValueError('Invalid document reference range')
    elif operation in {'inspect', 'read', 'edit', 'convert', 'render'}:
        from .attachments import ID
        allowed = {'operation', 'input_path', 'source_job_id', 'source_file'} | ({'spec'} if operation == 'edit' else set()) | ({'target'} if operation == 'convert' else set())
        if set(value) - allowed or ('input_path' in value) == ('source_job_id' in value):
            raise ValueError('Select one document source')
        if 'input_path' in value and (not isinstance(value['input_path'], str) or not 1 <= len(value['input_path']) <= 512 or 'source_file' in value):
            raise ValueError('Invalid document source path')
        if 'source_job_id' in value and (not isinstance(value['source_job_id'], str) or not ID.fullmatch(value['source_job_id']) or not isinstance(value.get('source_file', 'output.docx'), str) or value.get('source_file', 'output.docx') not in {'original.docx', 'output.docx'}):
            raise ValueError('Invalid document source job')
        if operation == 'edit' and (not isinstance(value.get('spec'), dict) or len(encode(value['spec']).encode()) > 16384):
            raise ValueError('Invalid document edit specification')
        if operation == 'convert' and (not isinstance(value.get('target'), str) or value['target'] not in {'md', 'json', 'pdf'}):
            raise ValueError('Unsupported document conversion')
    else:
        raise ValueError('Unsupported document decision')
    return value


def capabilities(host, core, actor, conversation):
    if host is None:
        return {'available': False}
    project = core.conversation_project(actor, conversation)
    allowed = frozenset(op for op in ('create', 'inspect', 'read', 'edit', 'convert', 'render') if host.authorize(actor, project, conversation, op))
    binding = DocumentBinding(host.jobs, conversation, project, allowed_operations=allowed)
    info = binding.capabilities()
    return {'available': True, 'operations': sorted(set(info['operations']) | {'status', 'artifacts', 'reference', 'stop'}), 'convert_to': info['convert_to'],
            'specifications': info['specifications'], 'input_formats': info['input_formats'],
            'private_outputs_only': True, 'visual_verify': False}


def followup_receipt(receipt, operation, target=None):
    """Host-authored navigation hints, not new jobs or implicit tool execution."""
    result=dict(receipt)
    if result['state'] in {'failed','cancelled','interrupted'}:
        result['next_actions']=[]
        return result
    job=result['job_id']
    actions=[{'operation':'artifacts','job_id':job}]
    if operation in {'create','edit'}:
        actions.insert(0,{'operation':'convert','source_job_id':job,'source_file':'output.docx','target':'md'})
        actions.append({'operation':'reference','job_id':job,'reference_name':'document.json','limit':2000})
    elif operation=='read' or operation=='convert' and target in {'md','json'}:
        name='content.json' if target=='json' else 'content.md'
        actions.insert(0,{'operation':'reference','job_id':job,'reference_name':name,'limit':2000})
    result['next_actions']=actions
    return result


def wait_result(host, core, actor, data, job):
    ready = host.wait_source(core, actor, data, job)
    if ready['state'] in {'queued', 'running'}:
        return {'error': 'Source document is still processing; no dependent operation was submitted.',
                'error_code': 'document_source_pending', 'source_job_id': job}
    if ready['state'] != 'completed':
        return {'error': 'Source document did not complete; no dependent operation was submitted.',
                'error_code': 'document_source_terminal', 'source_job_id': job, 'source_state': ready['state']}
    return None


def execute(host, core, actor, data, index, value):
    value = validate(value)
    if host is None:
        return {'error': 'Document service unavailable'}
    conversation = data['conversation']
    if value['operation'] in {'create', 'inspect', 'read', 'edit', 'convert', 'render'}:
        enabled = capabilities(host, core, actor, conversation)
        if value['operation'] not in enabled['operations'] or value['operation'] == 'convert' and value['target'] not in enabled['convert_to']:
            raise ValueError('Document operation is not enabled')
        source, name = None, None
        if value['operation'] == 'create':
            from skyra_file_skills.formats.word.author import validate_create_spec
            try:
                validate_create_spec(value['spec'])
            except ValueError:
                return {'error_code':'invalid_document_specification',
                        'error':'No job started. Follow create_schema and create_example. Table rows must match headers; total content and run limits still apply.'}
        if value['operation'] != 'create':
            if 'input_path' in value:
                from .document_inputs import capture_document_inputs
                path = value['input_path']
                if path.startswith('attachment:'):
                    attachment = path.removeprefix('attachment:')
                    selected = {row['id']: row for row in data['context'].get('project_context', {}).get('attachments', [])}
                    if attachment not in selected:
                        raise ValueError('Document attachment outside turn scope')
                    snapshot = capture_document_inputs(core, actor, conversation, attachment_ids=[attachment])
                    if hashlib.sha256(snapshot.inputs[0].data).hexdigest() != selected[attachment]['sha256']:
                        raise ValueError('Document attachment changed')
                else:
                    snapshot = capture_document_inputs(core, actor, conversation, workspace_paths=[path])
                source, name = snapshot.inputs[0].data, snapshot.inputs[0].name
            else:
                from skyra_file_skills.document_agent import ArtifactHandle
                pending = wait_result(host, core, actor, data, value['source_job_id'])
                if pending is not None:
                    return pending
                owner, project, record = host.documents._owned(core, actor, conversation, value['source_job_id'], 'artifacts')
                if record['state'] != 'completed' or record['artifact'] is None:
                    raise ValueError('Source document not complete')
                source = host.jobs.artifacts.read(owner, project, ArtifactHandle(**record['artifact']), value.get('source_file', 'output.docx'))
                name = 'source.docx'
        request,_,fingerprint=DocumentJobRequest(value['operation'],data=source,name=name,
            spec=value.get('spec'),target=value.get('target')).prepare()
        request_id=hashlib.sha256(encode(['document-tool-v2',data['id'],fingerprint]).encode()).hexdigest()[:32]
        try:receipt=host.submit_turn(core, actor, data, request_id,request)
        except DocumentAdmissionUnavailable:
            return {'error_code':'document_admission_unconfirmed',
                    'error':'The existing admission could not be confirmed. No job was restarted. Check its recorded status before making a new request.'}
        return followup_receipt(receipt,value['operation'],value.get('target'))
    if value['operation'] == 'status':
        return host.documents.status(core, actor, conversation, value['job_id'])
    if value['operation'] == 'stop':
        return host.documents.stop(core, actor, conversation, value['job_id'])
    if value['operation'] == 'reference':
        pending = wait_result(host, core, actor, data, value['job_id'])
        if pending is not None:
            return pending
        owner, project, _ = host.documents._owned(core, actor, conversation, value['job_id'], 'artifacts')
        binding = DocumentBinding(host.jobs, owner, project, allowed_operations=frozenset())
        return binding.reference(value['job_id'], value['reference_name'], value.get('offset', 0), value.get('limit', 2000))
    pending = wait_result(host, core, actor, data, value['job_id'])
    if pending is not None:
        return pending
    return host.documents.artifacts(core, actor, conversation, value['job_id'])
