from io import BytesIO
import shutil

import pytest
from PIL import Image, ImageDraw, ImageFont
from docx import Document

from app.api.routes import _extract_document


@pytest.mark.skipif(shutil.which('tesseract') is None, reason='Native Tesseract executable is not installed.')
def test_png_ocr_extracts_claim_text():
    image = Image.new('RGB', (500, 55), 'white')
    draw = ImageDraw.Draw(image)
    draw.text((8, 12), 'CLAIM AMOUNT INR 85000', font=ImageFont.load_default(), fill='black')
    image = image.resize((2000, 220), Image.Resampling.LANCZOS)
    stream = BytesIO()
    image.save(stream, format='PNG')

    text, status, error = _extract_document(stream.getvalue(), '.png')

    assert status == 'extracted', error
    assert 'CLAIM AMOUNT' in text
    assert '85000' in text


@pytest.mark.skipif(shutil.which('tesseract') is None, reason='Native Tesseract executable is not installed.')
def test_ocr_upscales_and_recovers_low_contrast_small_text():
    image = Image.new('RGB', (420, 70), (238, 238, 238))
    draw = ImageDraw.Draw(image)
    draw.text((8, 18), 'POLICY NUMBER POL 123456', font=ImageFont.load_default(), fill=(145, 145, 145))
    stream = BytesIO()
    image.save(stream, format='PNG')

    text, status, error = _extract_document(stream.getvalue(), '.png')

    assert status == 'extracted', error
    assert 'POLICY' in text.upper()
    assert '123456' in text


def test_docx_document_text_is_extracted():
    document = Document()
    document.add_paragraph('Claimant Name: Document Test')
    document.add_table(rows=1, cols=2)
    document.tables[0].cell(0, 0).text = 'Claim Amount'
    document.tables[0].cell(0, 1).text = 'INR 12500'
    stream = BytesIO()
    document.save(stream)

    text, status, error = _extract_document(stream.getvalue(), '.docx')

    assert status == 'extracted', error
    assert 'Claimant Name: Document Test' in text
    assert 'INR 12500' in text


def test_pdf_text_is_extracted_without_ocr_and_keeps_page_boundaries():
    import fitz

    document = fitz.open()
    page = document.new_page(width=300, height=200)
    page.insert_text((40, 60), 'Claimant Name: PDF Test')
    page.insert_text((40, 90), 'Policy Number: PDF-POL-123')
    page.insert_text((40, 120), 'Claim Amount: INR 4200')
    second_page = document.new_page(width=300, height=200)
    second_page.insert_text((40, 60), 'Incident Date: 2026-03-14')
    stream = BytesIO(document.tobytes())
    document.close()

    text, status, error = _extract_document(stream.getvalue(), '.pdf')

    assert status == 'extracted', error
    assert '[PAGE 1]' in text
    assert '[PAGE 2]' in text
    assert 'PDF Test' in text
    assert 'PDF-POL-123' in text
    assert 'Incident Date: 2026-03-14' in text
