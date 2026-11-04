"""Public authoring schemas; runtime validation still enforces aggregate limits."""
from .author import STYLES


def object_schema(properties, required=()):
    return {'type': 'object', 'additionalProperties': False,
            'properties': properties, 'required': list(required)}


FONT = {'type': 'string', 'minLength': 1, 'maxLength': 80, 'pattern': r'^[^/\\:<>{}\x00-\x1f]+$'}
COLOR = {'type': 'string', 'pattern': '^[0-9a-fA-F]{6}$'}
TEXT = {'type': 'string', 'maxLength': 4000}
RUN = object_schema({'text': TEXT, 'bold': {'type': 'boolean'},
                     'italic': {'type': 'boolean'}, 'underline': {'type': 'boolean'},
                     'font_family': FONT, 'size_pt': {'type': 'number', 'minimum': 6, 'maximum': 72},
                     'color': COLOR}, ['text'])
RUNS = {'type': 'array', 'minItems': 1, 'maxItems': 100, 'items': RUN}
PARAGRAPH = object_schema({'kind': {'type': 'string', 'enum': ['paragraph']},
                           'style': {'type': 'string', 'enum': sorted(STYLES)},
                           'runs': RUNS}, ['kind', 'runs'])
CELLS = {'type': 'array', 'minItems': 1, 'maxItems': 12,
         'items': {'type': 'string', 'maxLength': 1000}}
TABLE = object_schema({'kind': {'type': 'string', 'enum': ['table']},
                       'headers': CELLS,
                       'rows': {'type': 'array', 'maxItems': 100, 'items': CELLS}},
                      ['kind', 'headers', 'rows'])
CREATE_SCHEMA = object_schema({
    'schema_version': {'type': 'integer', 'enum': [1]},
    'title': {'type': 'string', 'minLength': 1, 'maxLength': 200},
    'theme': object_schema({'font_family': FONT,
                            'body_size_pt': {'type': 'number', 'minimum': 8, 'maximum': 24},
                            'accent_color': COLOR,
                            'margin_mm': {'type': 'number', 'minimum': 10, 'maximum': 40}}),
    'blocks': {'type': 'array', 'maxItems': 200, 'items': {'anyOf': [PARAGRAPH, TABLE]}}},
    ['schema_version', 'title', 'blocks'])
EDIT_SCHEMA = object_schema({
    'expected_sha256': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
    'changes': {'type': 'array', 'minItems': 1, 'maxItems': 20,
                'items': object_schema({
                    'locator': {'type': 'string', 'pattern': '^body/block/[1-9][0-9]{0,5}$'},
                    'expected_text_sha256': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
                    'runs': RUNS}, ['locator', 'expected_text_sha256', 'runs'])}},
    ['expected_sha256', 'changes'])
