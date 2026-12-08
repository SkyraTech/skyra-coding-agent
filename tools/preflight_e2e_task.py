"""Offline supervisor planning, never an authority grant or provider invocation.

Estimate the outgoing view before submitting a new task. Canonical admission and
the provider's final byte guard still validate the actual post-baseline request.
No credentials, history writes, budget mutations, tools or network requests.
"""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

PRODUCT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT.parent / 'skyra-jarvis/workers/coding'))
sys.path.insert(0, str(PRODUCT / 'services/coding/src'))
from build_e2e import SourceWindowProvider
from skyra_coding import Workspace
from jarvis_runtime.responses import ContextBudgetExceeded
from jarvis_runtime.runtime import HOST_BOUND_SCHEMA
from skyra_coding_service.canonical import encode
from jarvis_core.limits import SELECTED_CONTEXT_FILES, SELECTED_CONTEXT_BYTES


def preview(scope, goal, database=None):
    if type(goal) is not str or not 1 <= len(goal) <= 8000:
        raise ValueError('Bounded task goal required')
    scope = Path(scope).resolve()
    config = json.loads((scope / 'session.json').read_text(encoding='utf-8'))
    workspace = Workspace(scope / 'snapshot')
    context = None
    if database is not None:
        uri = Path(database).resolve().as_uri() + '?mode=ro'
        connection = sqlite3.connect(uri, uri=True)
        try:
            row = connection.execute('SELECT context FROM repair_proposals WHERE project=? AND resource=? ORDER BY created DESC,rowid DESC LIMIT 1',
                (config['project'], config.get('resource', 'workspace:e2e'))).fetchone()
            if row:
                context = json.loads(row[0])
        finally:
            connection.close()
    if context is None:
        context = dict(mode='feature', edit_protocol='host-bound-v2', skills=[], schema=HOST_BOUND_SCHEMA,
            profile_sha256='0' * 64, instruction_sha256='0' * 64,
            diagnostics=dict(task='0' * 32, evidence='0' * 64, exit_code=1,
                output='x' * min(config.get('max_diagnostic_bytes') or 1024, 8000)))
    protected = set(config['protected'])
    selected = [workspace.read(name) for name in config['files']]
    selected_bytes = len(encode(selected).encode('utf-8'))
    if len(selected) > SELECTED_CONTEXT_FILES or selected_bytes > SELECTED_CONTEXT_BYTES:
        return dict(state='reduce_context', reason='selected_context_limit',
            selected_files=len(selected), selected_bytes=selected_bytes,
            selected_byte_limit=SELECTED_CONTEXT_BYTES, estimate_only=True,
            network_calls=0, mutations=False)
    context['files'] = [{**item, 'protected': item['path'] in protected} for item in selected]
    context['goal'] = goal
    limit = config.get('max_context_bytes', 24000)
    wrapper = SourceWindowProvider(object(), scope, config.get('source_views', {}),
        max_context_bytes=limit, max_diagnostic_bytes=config.get('max_diagnostic_bytes'))
    # Margin covers small changes in fresh baseline timestamps/paths/diagnostics.
    margin = 256
    try:
        projected = wrapper.project(json.dumps(context))
        size = len(projected.encode('utf-8'))
        state = 'ready_estimate' if size + margin <= limit else 'reduce_context'
    except ContextBudgetExceeded:
        size = None
        state = 'reduce_context'
    return dict(state=state, estimated_bytes=size, safety_margin_bytes=margin,
        limit_bytes=limit, selected_files=len(selected), selected_bytes=selected_bytes,
        selected_byte_limit=SELECTED_CONTEXT_BYTES,
        estimate_only=True, network_calls=0, mutations=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', required=True, type=Path)
    goal_input = parser.add_mutually_exclusive_group(required=True)
    goal_input.add_argument('--goal-file', type=Path)
    goal_input.add_argument('--goal-stdin', action='store_true')
    parser.add_argument('--database', type=Path)
    args = parser.parse_args()
    goal = sys.stdin.read(8002) if args.goal_stdin else args.goal_file.read_text(encoding='utf-8')
    result = preview(args.scope, goal, args.database)
    print(json.dumps(result))
    raise SystemExit(0 if result['state'] == 'ready_estimate' else 2)


if __name__ == '__main__':
    main()
