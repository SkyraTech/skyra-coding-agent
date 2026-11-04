"""Content-free renderer failures shared by worker, journal and application."""
from .client import DocumentAgentError

WORKER_RENDER_FAILURES=frozenset({'native_rendering_unavailable','renderer_version_timeout',
    'renderer_version_failed','renderer_conversion_timeout','renderer_conversion_failed',
    'renderer_output_missing'})
RENDER_FAILURES=WORKER_RENDER_FAILURES|{'renderer_process_failed','renderer_deadline_exceeded'}


class NativeRenderError(DocumentAgentError):
    def __init__(self,code):
        if type(code) is not str or code not in RENDER_FAILURES:
            raise ValueError('Invalid renderer failure classification')
        self.code=code
        super().__init__('Native rendering unavailable: '+code)
