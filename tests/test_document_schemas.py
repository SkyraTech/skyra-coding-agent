"""Provider-advertised Word contracts checked against the real authoring engine."""
import copy
import hashlib
import sys
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'packages/file-skills/src'))
from skyra_file_skills.formats.word.schema import CREATE_SCHEMA,EDIT_SCHEMA
from skyra_file_skills.formats.word.author import create_word,edit_word
try:
    import jsonschema
except ImportError:
    jsonschema=None


@unittest.skipIf(jsonschema is None,'Optional schema test validator unavailable')
class DocumentSchemaTests(unittest.TestCase):
    def test_real_create_and_exact_hash_edit_follow_public_contract(self):
        spec={'schema_version':1,'title':'Synthetic schema acceptance','blocks':[
            {'kind':'paragraph','style':'Heading 1','runs':[{'text':'Scope','bold':True}]},
            {'kind':'table','headers':['Item','Status'],'rows':[['Menu','Planned'],['Booking','Planned']]}]}
        jsonschema.Draft202012Validator.check_schema(CREATE_SCHEMA)
        jsonschema.validate(spec,CREATE_SCHEMA)
        original=create_word(spec)
        change={'expected_sha256':hashlib.sha256(original).hexdigest(),'changes':[
            {'locator':'body/block/2','expected_text_sha256':hashlib.sha256(b'Scope').hexdigest(),
             'runs':[{'text':'Reviewed scope'}]}]}
        jsonschema.validate(change,EDIT_SCHEMA)
        self.assertNotEqual(original,edit_word(original,change))

    def test_invalid_fields_and_measurements_are_rejected_by_schema_and_engine(self):
        base={'schema_version':1,'title':'Synthetic','blocks':[]}
        cases=[dict(base,theme={'margin_mm':0}),dict(base,theme={'font_family':'../font'}),
               dict(base,unknown=True),dict(base,blocks=[{'kind':'paragraph','runs':[{'text':'x','color':'purple'}]}])]
        for spec in cases:
            with self.subTest(spec=spec),self.assertRaises(jsonschema.ValidationError):jsonschema.validate(spec,CREATE_SCHEMA)
            with self.assertRaises(ValueError):create_word(spec)

    def test_edit_count_and_locator_limits_match_engine(self):
        spec={'expected_sha256':'a'*64,'changes':[{'locator':'body/block/0',
              'expected_text_sha256':'b'*64,'runs':[{'text':'x'}]}]}
        with self.assertRaises(jsonschema.ValidationError):jsonschema.validate(spec,EDIT_SCHEMA)
        spec['changes'][0]['locator']='body/block/1'
        spec['changes']=[copy.deepcopy(spec['changes'][0]) for _ in range(21)]
        with self.assertRaises(jsonschema.ValidationError):jsonschema.validate(spec,EDIT_SCHEMA)

    def test_aggregate_table_mismatch_is_rejected_before_job_execution(self):
        from skyra_file_skills.document_agent import DocumentJobRequest,DocumentAgentError
        spec={'schema_version':1,'title':'Synthetic','blocks':[
            {'kind':'table','headers':['A','B'],'rows':[['A']]}]}
        jsonschema.validate(spec,CREATE_SCHEMA)  # Cross-field equality is an engine check.
        with self.assertRaises(DocumentAgentError):DocumentJobRequest('create',spec=spec).prepare()


if __name__=='__main__':unittest.main()
