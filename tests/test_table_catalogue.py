"""Real table relationships, bounded discovery and cell-range follow-up."""
import io
import json
import sys
import unittest
import zipfile
from skyra_file_skills import FileReadError
from skyra_file_skills.documents import DocumentReader
from skyra_file_skills.table_catalogue import discover,validate


def workbook_bytes(count=1):
    from openpyxl import Workbook
    from openpyxl.worksheet.table import Table
    book=Workbook();book.active.title='Sales'
    sheet=book.active
    for i in range(count):
        row=1+i*4
        for offset,values in enumerate((['Name','Total'],['TABLE_SELECTED_EVIDENCE',12],['Second',13])):
            sheet.cell(row+offset,1,values[0]);sheet.cell(row+offset,2,values[1])
        sheet.add_table(Table(displayName='Orders'+str(i+1),ref=f'A{row}:B{row+2}'))
    output=io.BytesIO();book.save(output);book.close();return output.getvalue()


def rewrite(data,name,transform):
    output=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source,zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():target.writestr(item.filename,transform(source.read(item.filename)) if item.filename==name else source.read(item.filename))
    return output.getvalue()


class TableTests(unittest.TestCase):
    def test_discover_then_read_exact_table_cells(self):
        raw=workbook_bytes();reader=DocumentReader(sys.executable)
        result=reader.read(raw,'sales.xlsx');table=result['workbook']['tables'][0]
        self.assertEqual({'name':'Orders1','sheet_name':'Sales','range':'A1:B3'},table)
        result=reader.read(raw,'sales.xlsx',sheet_name=table['sheet_name'],cell_range=table['range'])
        self.assertIn('TABLE_SELECTED_EVIDENCE',result['content']);self.assertEqual(6,result['workbook']['selection']['cells_examined'])
    def test_discovery_is_bounded_and_true_partial(self):
        tables,limited=discover(workbook_bytes(21));self.assertEqual(20,len(tables));self.assertTrue(limited)
    def test_unreferenced_table_is_not_invented(self):
        # Use the parsed structure rather than relying on serialization whitespace.
        from defusedxml import ElementTree as SafeTree
        from xml.etree.ElementTree import tostring
        def remove(data):
            root=SafeTree.fromstring(data);parts=root.find('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}tableParts')
            if parts is not None:root.remove(parts)
            return tostring(root)
        raw=rewrite(workbook_bytes(),'xl/worksheets/sheet1.xml',remove)
        self.assertEqual(([],False),discover(raw))
    def test_external_or_outside_table_relationship_fails(self):
        for replacement in (b'http://127.0.0.1:1/table.xml',b'../../outside.xml'):
            raw=rewrite(workbook_bytes(),'xl/worksheets/_rels/sheet1.xml.rels',lambda data:data.replace(b'/xl/tables/table1.xml',replacement))
            with self.assertRaises(FileReadError):discover(raw)
    def test_parent_rejects_invalid_ranges_or_duplicate_names(self):
        with self.assertRaises(FileReadError):validate([{'name':'Orders','sheet_name':'Sales','range':'A0:B2'}],False)
        row={'name':'Orders','sheet_name':'Sales','range':'A1:B3'}
        with self.assertRaises(FileReadError):validate([dict(row),dict(row)],False)
        # Large references are metadata; actual reads still enforce 500-cell limits.
        validate([{'name':'Orders','sheet_name':'Sales','range':'A1:B5000'}],False)
    def test_sensitive_names_are_redacted(self):
        tables=[{'name':'password_table','sheet_name':'Sales','range':'A1:B3'}];validate(tables,False)
        self.assertNotIn('password_table',json.dumps(tables))


if __name__=='__main__':unittest.main()
