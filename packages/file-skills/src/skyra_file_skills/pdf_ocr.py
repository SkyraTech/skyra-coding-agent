"""Bounded PDFium page rendering, without JavaScript/form initialization."""
import io
import math

def extract_page(data,page_number):
    import pypdfium2 as pdfium
    from .image_ocr import extract_image
    document=pdfium.PdfDocument(data)
    try:
        page=document[page_number]
        try:
            width,height=page.get_size()
            if not all(math.isfinite(value) and 0<value<=20_000 for value in (width,height)):
                raise ValueError('Unsupported page geometry')
            scale=min(2.0,1800/max(width,height))
            if scale<=0 or math.ceil(width*scale)*math.ceil(height*scale)>4_000_000:
                raise ValueError('Rendered page limit')
            bitmap=page.render(scale=scale,draw_annots=False)
            try:
                image=bitmap.to_pil().convert('RGB');image.info.clear()
                output=io.BytesIO();image.save(output,format='PNG')
            finally:bitmap.close()
        finally:page.close()
    finally:document.close()
    result=extract_image(output.getvalue(),'.png',timeout=3)
    for unit in result['units']:
        unit['locator']='page '+str(page_number+1)+', rendered '+unit['locator']
    result['warnings']=['Page '+str(page_number+1)+': '+warning for warning in result['warnings']]
    return result
