"""One host-selected principal/project. No paths, secrets or identity from MCP."""
from dataclasses import dataclass
from types import MappingProxyType

from .artifacts import ArtifactHandle, ID, HASH, digest, encoded
from .client import DocumentAgentError
from .jobs import DocumentJobs, DocumentJobRequest
from .job_journal import OPERATIONS


@dataclass(frozen=True)
class DocumentInput:
    input_id: str
    name: str
    data: bytes


class DocumentBinding:
    """Trusted host construction only; permission changes invalidate this binding."""

    def __init__(self, jobs, actor, project, *, inputs=(), allowed_operations=frozenset({'inspect', 'read'}), allow_stop=False):
        if not isinstance(jobs, DocumentJobs) or any(not isinstance(value, str) or not ID.fullmatch(value) for value in (actor, project)):
            raise DocumentAgentError('Invalid document MCP scope')
        if not isinstance(allowed_operations, frozenset) or not allowed_operations <= OPERATIONS or type(allow_stop) is not bool:
            raise DocumentAgentError('Invalid document MCP policy')
        if not isinstance(inputs, (tuple, list)) or len(inputs) > 20:
            raise DocumentAgentError('Document MCP input limit exceeded')
        approved = {}
        for item in inputs:
            if not isinstance(item, DocumentInput) or not isinstance(item.input_id, str) or not ID.fullmatch(item.input_id) or item.input_id in approved:
                raise DocumentAgentError('Invalid document MCP input')
            DocumentJobRequest('inspect', item.data, item.name).prepare()
            approved[item.input_id] = item
        self.jobs, self.actor, self.project = jobs, actor, project
        self.inputs = MappingProxyType(approved)
        self.allowed_operations, self.allow_stop = allowed_operations, allow_stop
        self.revision = self._current_revision()

    def _current_revision(self):
        try:
            value = self.jobs.artifacts.authorize(self.actor, self.project)
        except Exception:
            raise DocumentAgentError('Document MCP access unavailable') from None
        if not isinstance(value, str) or not HASH.fullmatch(value):
            raise DocumentAgentError('Document MCP access unavailable')
        return value

    def check(self):
        if self._current_revision() != self.revision:
            raise DocumentAgentError('Document MCP permission changed')

    def capabilities(self):
        self.check()
        core = self.jobs.agent.capabilities()
        formats = core['formats']['docx']
        specifications = {}
        if 'create' in self.allowed_operations:
            from ..formats.word.author import STYLES
            from ..formats.word.schema import CREATE_SCHEMA
            specifications['create_schema'] = CREATE_SCHEMA
            specifications['create_example'] = {'schema_version': 1, 'title': 'Document title',
                'theme': {'font_family': 'Arial', 'body_size_pt': 11, 'accent_color': '2457C5', 'margin_mm': 22},
                'blocks': [{'kind': 'paragraph', 'style': 'Heading 1', 'runs': [{'text': 'Section heading'}]},
                           {'kind': 'paragraph', 'runs': [{'text': 'Body text', 'bold': False, 'italic': False}]},
                           {'kind': 'table', 'headers': ['Item', 'Status'], 'rows': [['Example', 'Draft']]}]}
            specifications['paragraph_styles'] = sorted(STYLES)
            specifications['run_optional_fields'] = ['bold', 'italic', 'underline', 'font_family', 'size_pt', 'color']
        if 'edit' in self.allowed_operations:
            from ..formats.word.schema import EDIT_SCHEMA
            specifications['edit_schema'] = EDIT_SCHEMA
            specifications['edit_template'] = {'expected_sha256': '<source DOCX hash from documents_artifacts>',
                'changes': [{'locator': 'body/block/N', 'expected_text_sha256': '<exact block text hash from document.json>',
                             'runs': [{'text': 'Replacement text'}]}]}
        return {'schema_version': 1, 'agent': 'skyra-document-agent', 'transport_scope': 'local-owner-project',
                'operations': sorted(op for op in self.allowed_operations if formats.get(op) is not False),
                'convert_to': formats['convert_to'] if 'convert' in self.allowed_operations else [],
                'input_formats': ['docx'], 'edit_scope': formats['edit'] if 'edit' in self.allowed_operations else None, 'engine_limits': core['limits'],
                'render_limits': core['render_limits'], 'specifications': specifications,
                'stop': self.allow_stop, 'arbitrary_paths': False, 'binary_content_returned': False,
                'reference_max_chars': 8192, 'approved_inputs_max': 20, 'visual_verify': False}

    def input_list(self):
        self.check()
        return {'inputs': [{'input_id': item.input_id, 'name': item.name, 'size_bytes': len(item.data), 'sha256': digest(item.data)} for item in self.inputs.values()]}

    @staticmethod
    def projection(record):
        return {key: record[key] for key in ('job_id', 'operation', 'state', 'execution', 'created_at', 'updated_at', 'failure')} | {'has_artifacts': record['artifact'] is not None}

    def status(self, job_id):
        self.check()
        return self.projection(self.jobs.status(self.actor, self.project, job_id))

    def stop(self, job_id):
        self.check()
        if not self.allow_stop:
            raise DocumentAgentError('Document MCP Stop unavailable')
        return self.projection(self.jobs.stop(self.actor, self.project, job_id))

    def handle(self, job_id):
        self.check()
        record = self.jobs.status(self.actor, self.project, job_id)
        if record['state'] != 'completed' or record['artifact'] is None:
            raise DocumentAgentError('Completed document output unavailable')
        return ArtifactHandle(**record['artifact'])

    def start(self, *, job_id, operation, input_id=None, source_job_id=None, source_file='output.docx', spec=None, target=None):
        self.check()
        capabilities = self.capabilities()
        if operation not in capabilities['operations'] or (operation == 'convert' and target not in capabilities['convert_to']):
            raise DocumentAgentError('Document MCP operation unavailable')
        if len(encoded(spec)) > 32768:
            raise DocumentAgentError('Document MCP specification limit exceeded')
        if operation == 'create':
            if input_id is not None or source_job_id is not None:
                raise DocumentAgentError('Creation cannot select an input')
            data, name = None, None
        else:
            if (input_id is None) == (source_job_id is None):
                raise DocumentAgentError('Select one approved input')
            if input_id is not None:
                if input_id not in self.inputs:
                    raise DocumentAgentError('Approved document input unavailable')
                item = self.inputs[input_id]
                data, name = item.data, item.name
            else:
                if source_file not in {'original.docx', 'output.docx'}:
                    raise DocumentAgentError('Unsupported source artifact')
                data = self.jobs.artifacts.read(self.actor, self.project, self.handle(source_job_id), source_file)
                name = 'source.docx'
        self.check()
        record = self.jobs.submit(self.actor, self.project, job_id, DocumentJobRequest(operation, data, name, spec, target))
        return self.projection(record)

    def artifacts(self, job_id):
        manifest = self.jobs.artifacts.describe(self.actor, self.project, self.handle(job_id))
        result = manifest['result']
        coverage = result.get('coverage', {})
        return {'job_id': job_id, 'files': [{'name': name, **entry} for name, entry in manifest['files'].items()],
                'render_completed': result.get('render_completed', False), 'render_verified': False,
                'page_coverage': {key: coverage[key] for key in ('total_pages', 'preview_pages', 'previews_complete') if key in coverage},
                'binary_delivery': 'host artifact adapter only; never implicit model content'}

    def reference(self, job_id, name, offset, limit):
        if name not in {'content.md', 'content.json', 'document.json'} or type(offset) is not int or not 0 <= offset <= 2_400_000 or type(limit) is not int or not 1 <= limit <= 8192:
            raise DocumentAgentError('Invalid document reference window')
        handle = self.handle(job_id)
        manifest = self.jobs.artifacts.describe(self.actor, self.project, handle)
        entry = manifest['files'].get(name)
        if entry is None or entry['content_class'] != 'reference' or entry['size_bytes'] > 2_400_000:
            raise DocumentAgentError('Document reference unavailable')
        text = self.jobs.artifacts.read(self.actor, self.project, handle, name).decode('utf-8')
        if offset > len(text):
            raise DocumentAgentError('Document reference offset unavailable')
        end = min(len(text), offset + limit)
        return {'job_id': job_id, 'name': name, 'text': text[offset:end], 'offset': offset, 'next_offset': end,
                'total_chars': len(text), 'truncated': end < len(text), 'sha256': entry['sha256'],
                'untrusted_document_content': True, 'visual_verified': False}
