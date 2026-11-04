"""Real local OCR; generated English test images, never user files or model APIs."""
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from skyra_file_skills.documents import DocumentReader
from skyra_file_skills import FileReadError,skill

TESSERACT=Path('C:/Program Files/Tesseract-OCR/tesseract.exe')

def image(text='SKYRA TEST INVOICE 142',format='PNG'):
    from PIL import Image,ImageDraw,ImageFont
    value=Image.new('RGB',(1200,220),'white')
    font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',48)
    ImageDraw.Draw(value).text((30,50),text,font=font,fill='black')
    output=io.BytesIO();value.save(output,format=format);return output.getvalue()

@unittest.skipUnless(TESSERACT.is_file() and __import__('importlib.util',fromlist=['find_spec']).find_spec('PIL'),'Local Tesseract/Pillow unavailable')
class ImageTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'SKYRA_OCR_EXECUTABLE':str(TESSERACT)});self.env.start();self.addCleanup(self.env.stop)
        self.reader=DocumentReader(sys.executable)
    def test_real_png_jpeg_ocr_with_geometry_and_uncertainty(self):
        for ext,format in [('.png','PNG'),('.jpg','JPEG')]:
            with self.subTest(ext=ext):
                result=self.reader.read(image(format=format),'screenshot'+ext)
                self.assertIn('SKYRA TEST INVOICE 142',result['content']);self.assertIn('pixels (',result['units'][0]['locator'])
                self.assertTrue(any('may contain errors' in notice for notice in result['warnings']))
                self.assertTrue(any('does not interpret' in notice for notice in result['warnings']))
    def test_blank_image_is_not_claimed_to_contain_no_text(self):
        result=self.reader.read(image(''),'blank.png')
        self.assertEqual([],result['units']);self.assertTrue(any('does not establish' in notice for notice in result['warnings']))
    def test_sensitive_recognized_lines_are_redacted(self):
        result=self.reader.read(image('password = PRIVATE123'),'sample.png')
        self.assertNotIn('PRIVATE123',str(result));self.assertTrue(result['redacted'])
    def test_corrupt_and_mismatched_images_fail_closed(self):
        for data,name in [(b'\x89PNG\r\n\x1a\ninvalid','sample.png'),(image(),'sample.jpg'),(b'url https://example.invalid','sample.png')]:
            with self.subTest(name=name),self.assertRaises(FileReadError):self.reader.read(data,name)
    def test_pixel_limit(self):
        from PIL import Image
        value=Image.new('1',(2100,2000));output=io.BytesIO();value.save(output,format='PNG')
        with self.assertRaises(FileReadError):self.reader.read(output.getvalue(),'large.png')
    def test_unconfigured_ocr_is_not_fake_success(self):
        with patch.dict(os.environ,{'SKYRA_OCR_EXECUTABLE':''}):
            with self.assertRaises(FileReadError):self.reader.read(image(),'sample.png')
    def test_project_image_uses_shared_authorized_tool(self):
        import tempfile
        from skyra_file_skills import LocalFiles,FileTools
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':sys.executable}):
            root=Path(folder);(root/'screenshot.png').write_bytes(image())
            tools=FileTools(LocalFiles(root,include_documents=True),lambda *args:True)
            self.assertEqual('screenshot.png',tools.execute('files.list',{'path':''})['entries'][0]['path'])
            result=tools.execute('files.read_text',{'path':'screenshot.png'})
            self.assertIn('SKYRA TEST INVOICE 142',result['content'])
    def test_metadata_not_passed_to_ocr(self):
        from PIL import Image,PngImagePlugin
        from skyra_file_skills.image_ocr import image_input
        value=Image.new('RGB',(100,100),'white');metadata=PngImagePlugin.PngInfo();metadata.add_text('comment','PRIVATE_METADATA_MARKER')
        output=io.BytesIO();value.save(output,format='PNG',pnginfo=metadata)
        normalized,_size=image_input(output.getvalue(),'.png')
        self.assertNotIn(b'PRIVATE_METADATA_MARKER',normalized)
    def test_image_skill_is_explicit(self):self.assertIn('cannot identify objects',skill('image-text-reading')['instructions'])

if __name__=='__main__':unittest.main()
