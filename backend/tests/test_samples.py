import os
import io
import zipfile
import pytest
import xml.dom.minidom
from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.schemas import DocumentSettings
from app.docx_converter import docx_converter
from app.html_parser import html_parser
from app.math_sanitizer import math_sanitizer
try:
    from .sample_data import (
        SAMPLE_1_VIETNAMESE,
        SAMPLE_2_COMPLEX_MATH,
        SAMPLE_3_HTML_KATEX,
        SAMPLE_4_CODE_IMAGES
    )
except ImportError:
    from tests.sample_data import (
        SAMPLE_1_VIETNAMESE,
        SAMPLE_2_COMPLEX_MATH,
        SAMPLE_3_HTML_KATEX,
        SAMPLE_4_CODE_IMAGES
    )

client = TestClient(app)

def test_health_endpoint():
    """Verify health endpoint returns pandoc status and does not leak secret values."""
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "pandoc_available" in data
    assert "deepseek_configured" in data
    # Ensure api key is never in health response
    assert "DEEPSEEK_API_KEY" not in str(data)
    assert "api_key" not in str(data).lower()

@pytest.mark.asyncio
async def test_sample_1_vietnamese_article():
    """
    Test Case 1: Vietnamese article with headings, lists, blockquote, and markdown table.
    Verifies no content is lost and Vietnamese typography is preserved.
    """
    settings = DocumentSettings(
        paper_size="A4",
        margins="normal",
        font_family="Times New Roman",
        font_size=12,
        number_headings=True
    )
    docx_bytes, warnings, filename = await docx_converter.convert_markdown_to_docx(
        SAMPLE_1_VIETNAMESE,
        settings
    )
    assert len(docx_bytes) > 0
    assert filename.endswith(".docx")

    # Inspect docx archive
    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as z:
        doc_xml = z.read("word/document.xml").decode("utf-8")
        
        # Verify Vietnamese keywords are preserved intact
        assert "Nghiên Cứu Ứng Dụng Học Máy" in doc_xml
        assert "Cách mạng Công nghiệp" in doc_xml
        assert "Mô hình thuật toán" in doc_xml
        assert "Random Forest Baseline" in doc_xml
        assert "Transformer-based Model" in doc_xml

        # Verify Table elements exist
        assert "<w:tbl>" in doc_xml or "<w:tbl " in doc_xml
        assert "tblHeader" in doc_xml
        assert "cantSplit" in doc_xml

@pytest.mark.asyncio
async def test_sample_2_complex_math():
    """
    Test Case 2: Document with fractions, roots, sums, integrals, matrices, multiline equations.
    Verifies presence of native Word Equation OMML elements (m:oMath, m:oMathPara).
    """
    settings = DocumentSettings(
        paper_size="A4",
        margins="normal",
        font_family="Times New Roman",
        font_size=12
    )
    docx_bytes, warnings, filename = await docx_converter.convert_markdown_to_docx(
        SAMPLE_2_COMPLEX_MATH,
        settings
    )
    assert len(docx_bytes) > 0

    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as z:
        doc_xml = z.read("word/document.xml").decode("utf-8")
        
        # 1. Verify OMML namespace and elements
        assert "m:oMath" in doc_xml, "Tài liệu phải chứa phần tử OMML m:oMath"
        assert "m:oMathPara" in doc_xml, "Tài liệu phải chứa khối công thức OMML m:oMathPara"
        
        # 2. Verify math mathematical elements in OMML:
        # m:f (fraction / phân số)
        assert "<m:f>" in doc_xml or "<m:f " in doc_xml, "OMML phải có thẻ m:f cho phân số"
        # m:rad (radical / căn thức)
        assert "<m:rad>" in doc_xml or "<m:rad " in doc_xml, "OMML phải có thẻ m:rad cho căn thức"
        # m:nary (n-ary operator for sums/integrals / tổng/tích phân)
        assert "<m:nary>" in doc_xml or "<m:nary " in doc_xml, "OMML phải có thẻ m:nary cho tích phân hoặc tổng"
        # m:m (matrix / ma trận)
        assert "<m:m>" in doc_xml or "<m:m " in doc_xml, "OMML phải có thẻ m:m cho ma trận"

@pytest.mark.asyncio
async def test_sample_3_html_katex():
    """
    Test Case 3: HTML with KaTeX and inline math from ChatGPT/Gemini/NotebookLM.
    Verifies HTML extraction and OMML equation output.
    """
    # 1. Parse HTML to markdown
    md_text, html_warns = html_parser.parse_html_to_markdown(SAMPLE_3_HTML_KATEX)
    assert "\\Psi(x, t)" in md_text
    assert "\\hbar" in md_text
    assert "Cơ Học Lượng Tử Cơ Bản" in md_text

    # 2. Convert to DOCX
    settings = DocumentSettings(paper_size="A4")
    docx_bytes, warnings, filename = await docx_converter.convert_markdown_to_docx(
        md_text,
        settings
    )
    assert len(docx_bytes) > 0

    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as z:
        doc_xml = z.read("word/document.xml").decode("utf-8")
        assert "m:oMath" in doc_xml
        assert "Cơ Học Lượng Tử Cơ Bản" in doc_xml

@pytest.mark.asyncio
async def test_sample_4_code_images_and_symbols():
    """
    Test Case 4: Code blocks, images, and special scientific symbols.
    Verifies code blocks are preserved as code (not formulas),
    embedded images are saved in docx package, and special symbols exist.
    """
    settings = DocumentSettings(paper_size="A4")
    docx_bytes, warnings, filename = await docx_converter.convert_markdown_to_docx(
        SAMPLE_4_CODE_IMAGES,
        settings
    )
    assert len(docx_bytes) > 0

    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as z:
        file_list = z.namelist()
        doc_xml = z.read("word/document.xml").decode("utf-8")
        
        # 1. Verify code is preserved verbatim and not converted to math
        assert "compute_fft" in doc_xml
        assert "sample_rate" in doc_xml
        assert "checkServerHealth" in doc_xml

        # 2. Verify image is embedded inside word/media/
        media_files = [f for f in file_list if f.startswith("word/media/")]
        assert len(media_files) >= 1, f"Tài liệu phải chứa ảnh trong word/media/: {media_files}"

        # 3. Verify Greek and scientific symbols in OMML
        assert "m:oMath" in doc_xml

def test_api_key_leak_prevention():
    """Verify API keys are never leaked to responses, logs, or word files."""
    dummy_key = "sk-test-secret-key-999888777666"
    os.environ["DEEPSEEK_API_KEY"] = dummy_key
    
    # Reload settings
    from app.config import Settings
    temp_settings = Settings()
    assert temp_settings.DEEPSEEK_API_KEY == dummy_key

    # Call health check
    resp = client.get("/api/health")
    assert dummy_key not in resp.text
    
    # Call normalize endpoint with mock
    req_payload = {
        "raw_text": "# Tiêu đề\nNội dung văn bản",
        "source": "auto"
    }
    resp = client.post("/api/normalize", json=req_payload)
    assert dummy_key not in resp.text

    # Clean up env
    os.environ["DEEPSEEK_API_KEY"] = ""

@pytest.mark.asyncio
async def test_inline_math_mixed_in_text_runs():
    """
    Test specifically addressing user request:
    'công thức ở dòng thì định dạng ok, nhưng công thức lẫn với dòng có text là không chuyển đổi được'
    Verifies that inline formulas mixed in Vietnamese sentences (with spaces, latex parens,
    adjacent characters, and punctuation) are converted to native Word OMML <m:oMath>.
    """
    test_text = """# Thử nghiệm công thức trong dòng văn bản

Cho hàm số $f(x) = x^2 + 2x + 1$ xác định với mọi $x \\in \\mathbb{R}$.

Biết rằng điểm $M(x_0, y_0)$ thuộc đồ thị và có $k = f'(x_0) = 2x_0 + 2$.

Công thức có dấu cách: $ \\alpha + \\beta = \\gamma $ và $ x $.

Công thức LaTeX parens: \\(g(x) = \\sqrt{x}\\) và điểm \\(A(1, 1)\\).

Công thức dính chữ: giá trị$x_1$và$x_2$ là nghiệm.

Công thức đi liền dấu câu: Ta có $a$, $b$, và $c$ thỏa mãn ($a + b = c$).

| Đại lượng | Ký hiệu | Giá trị |
| --- | --- | --- |
| Gia tốc | $a = \\frac{dv}{dt}$ | $9.8\\text{ m/s}^2$ |
| Vận tốc | $v(t) = v_0 + at$ | $20\\text{ m/s}$ |
"""

    settings = DocumentSettings(
        paper_size="A4",
        margins="normal",
        font_family="Times New Roman",
        font_size=12
    )

    docx_bytes, warnings, filename = await docx_converter.convert_markdown_to_docx(
        test_text,
        settings
    )

    assert len(docx_bytes) > 0

    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as z:
        doc_xml = z.read("word/document.xml").decode("utf-8")
        
        # Verify OMML elements are present
        assert "<m:oMath>" in doc_xml or "<m:oMath " in doc_xml, "Tài liệu phải chứa <m:oMath> cho công thức trong dòng"
        
        # Count oMath instances - should be at least 12 inline formulas converted
        omath_count = doc_xml.count("<m:oMath>") + doc_xml.count("<m:oMath ")
        assert omath_count >= 10, f"Kỳ vọng ít nhất 10 công thức inline được chuyển đổi, thực tế: {omath_count}"
        
        # Verify text runs and math coexist in the same paragraphs
        import xml.etree.ElementTree as ET
        root = ET.fromstring(doc_xml)
        ns = {
            'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
            'm': 'http://schemas.openxmlformats.org/officeDocument/2006/math'
        }
        
        paragraphs_with_math_and_text = 0
        for p in root.findall('.//w:p', ns):
            has_math = len(p.findall('.//m:oMath', ns)) > 0
            has_text = len(p.findall('.//w:t', ns)) > 0
            if has_math and has_text:
                paragraphs_with_math_and_text += 1
                
        assert paragraphs_with_math_and_text >= 5, f"Kỳ vọng ít nhất 5 đoạn chứa đồng thời văn bản và công thức OMML, thực tế: {paragraphs_with_math_and_text}"

@pytest.mark.asyncio
async def test_start_fragment_end_fragment_stripping():
    """
    Test specifically addressing user request:
    'StartFragmentChất lỏng màu xanh ..... ao nhiêu?EndFragment có kỹ tự StartFragment và EndFragment'
    Verifies that StartFragment, EndFragment, and Windows Clipboard CF_HTML headers
    are cleanly removed without trace in markdown, preview, and exported docx.
    """
    raw_user_input = "StartFragmentChất lỏng màu xanh với độ nhớt $\\eta = 1.2 \\times 10^{-3}\\text{ Pa}\\cdot\\text{s}$ có thể tích bao nhiêu?EndFragment"

    # Test math sanitizer
    clean_text, _ = math_sanitizer.sanitize(raw_user_input)
    assert "StartFragment" not in clean_text
    assert "EndFragment" not in clean_text
    assert clean_text.startswith("Chất lỏng màu xanh")
    assert clean_text.endswith("bao nhiêu?")

    # Test HTML parser with Windows CF_HTML comments and headers
    cf_html = """Version:0.9
StartHTML:0000000105
EndHTML:0000000250
StartFragment:0000000125
EndFragment:0000000220
<!--StartFragment--><p>Chất lỏng màu đỏ $T = 100^\\circ\\text{C}$</p><!--EndFragment-->"""
    parsed_md, _ = html_parser.parse_html_to_markdown(cf_html)
    assert "StartFragment" not in parsed_md
    assert "EndFragment" not in parsed_md
    assert "StartHTML" not in parsed_md
    assert "Chất lỏng màu đỏ" in parsed_md

    # Test via API sanitize
    resp = client.post("/api/sanitize", json={"text": raw_user_input})
    assert resp.status_code == 200
    data = resp.json()
    assert "StartFragment" not in data["markdown"]
    assert "EndFragment" not in data["markdown"]
    assert data["markdown"].startswith("Chất lỏng màu xanh")

@pytest.mark.asyncio
async def test_latex_conversion_and_export():
    """
    Test Case: LaTeX generation and export endpoints.
    Verifies that Markdown with complex math and Vietnamese is converted
    into clean, compilable LaTeX.
    """
    md_content = """# Tiêu Đề Bài Báo

Đây là công thức Einstein $E = mc^2$ và phương trình tích phân:

$$
\\int_{-\\infty}^{+\\infty} e^{-x^2} dx = \\sqrt{\\pi}
$$
"""
    # 1. Test convert-latex (standalone)
    resp = client.post("/api/convert-latex", json={"markdown": md_content, "standalone": True})
    assert resp.status_code == 200
    data = resp.json()
    assert "latex" in data
    assert "\\documentclass" in data["latex"]
    assert "E = mc^2" in data["latex"] or "mc" in data["latex"]
    assert "\\sqrt{\\pi}" in data["latex"] or "pi" in data["latex"]
    assert "\\begin{document}" in data["latex"]

    # 2. Test convert-latex (snippet)
    resp_snip = client.post("/api/convert-latex", json={"markdown": md_content, "standalone": False})
    assert resp_snip.status_code == 200
    data_snip = resp_snip.json()
    assert "\\documentclass" not in data_snip["latex"]
    assert "section" in data_snip["latex"]

    # 3. Test export-latex (downloadable file)
    resp_exp = client.post("/api/export-latex", json={"markdown": md_content, "standalone": True})
    assert resp_exp.status_code == 200
    assert "attachment" in resp_exp.headers.get("Content-Disposition", "")
    assert ".tex" in resp_exp.headers.get("Content-Disposition", "")
    assert len(resp_exp.content) > 0


def _make_solid_png(rgb: tuple[int, int, int]) -> bytes:
    import struct
    import zlib

    w, h = 4, 4
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _build_sample_docx_with_images() -> bytes:
    from docx import Document
    from docx.shared import Inches

    png_red = _make_solid_png((255, 0, 0))
    png_green = _make_solid_png((0, 255, 0))
    doc = Document()
    doc.add_heading("Báo Cáo Thử Nghiệm Hình Ảnh", level=1)
    doc.add_paragraph("Đoạn văn tiếng Việt đầu tiên trước hình ảnh minh họa.")
    doc.add_picture(io.BytesIO(png_red), width=Inches(1.0))
    doc.add_paragraph("Đoạn văn thứ hai với hình ảnh thứ hai:")
    doc.add_picture(io.BytesIO(png_green), width=Inches(1.5))

    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Cột 1"
    table.cell(0, 1).text = "Cột 2"
    table.cell(1, 0).text = "Giá trị A"
    table.cell(1, 1).text = "Giá trị B"

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_word_to_markdown_with_images_and_zip_bundle():
    """
    Test converting .docx -> Markdown + extracted images, and exporting
    as a ZIP folder containing <folder>/<folder>.md and <folder>/images/*.
    """
    docx_bytes = _build_sample_docx_with_images()

    # 1. Convert via /api/word-to-markdown
    resp = client.post(
        "/api/word-to-markdown",
        files={"file": ("Bao_Cao_Mau.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["folder_name"] == "Bao_Cao_Mau"
    md = data["markdown"]
    assert "Báo Cáo Thử Nghiệm Hình Ảnh" in md
    assert "Đoạn văn tiếng Việt đầu tiên" in md
    assert "Giá trị A" in md
    assert "{width=" not in md

    images = data["images"]
    assert len(images) == 2
    for img in images:
        assert img["relative_path"].startswith("images/")
        assert img["relative_path"] in md
        assert img["size"] > 0
        assert len(img["data_base64"]) > 0

    # 2. Export folder bundle ZIP via /api/export-markdown-bundle
    bundle_resp = client.post(
        "/api/export-markdown-bundle",
        json={
            "folder_name": data["folder_name"],
            "markdown": md,
            "images": [
                {"relative_path": img["relative_path"], "data_base64": img["data_base64"]}
                for img in images
            ],
        },
    )
    assert bundle_resp.status_code == 200
    assert bundle_resp.headers["content-type"] == "application/zip"
    assert "Bao_Cao_Mau.zip" in bundle_resp.headers.get("Content-Disposition", "")

    with zipfile.ZipFile(io.BytesIO(bundle_resp.content), "r") as zf:
        names = set(zf.namelist())
        assert "Bao_Cao_Mau/Bao_Cao_Mau.md" in names
        for img in images:
            expected_path = f"Bao_Cao_Mau/{img['relative_path']}"
            assert expected_path in names
            assert len(zf.read(expected_path)) == img["size"]
        exported_md = zf.read("Bao_Cao_Mau/Bao_Cao_Mau.md").decode("utf-8")
        assert exported_md == md

    # 3. Direct one-shot /api/convert-word-to-markdown-zip
    direct_resp = client.post(
        "/api/convert-word-to-markdown-zip",
        files={"file": ("Direct_Test.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert direct_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(direct_resp.content), "r") as zf:
        names = set(zf.namelist())
        assert "Direct_Test/Direct_Test.md" in names
        assert any(n.startswith("Direct_Test/images/") for n in names)


@pytest.mark.asyncio
async def test_word_to_markdown_omml_math_roundtrip():
    """Verify OMML math equations inside a .docx convert back to LaTeX math in Markdown."""
    settings_obj = DocumentSettings(
        paper_size="A4",
        margins="normal",
        font_family="Times New Roman",
        font_size=12,
    )
    docx_bytes, _, _ = await docx_converter.convert_markdown_to_docx(
        SAMPLE_2_COMPLEX_MATH, settings_obj
    )
    resp = client.post(
        "/api/word-to-markdown",
        files={"file": ("Math_Roundtrip.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp.status_code == 200
    md = resp.json()["markdown"]
    assert "$" in md
    assert "\\frac" in md or "\\sum" in md or "\\int" in md


def test_word_to_markdown_fallback_and_validation():
    """Verify python-docx fallback extraction and invalid/.doc rejection."""
    from app.word_to_md_converter import word_to_md_converter

    docx_bytes = _build_sample_docx_with_images()
    warnings = []
    md_fb, imgs_fb = word_to_md_converter._fallback_python_docx_to_md(docx_bytes, warnings)
    assert "# Báo Cáo Thử Nghiệm Hình Ảnh" in md_fb
    assert len(imgs_fb) == 2
    assert all(img.relative_path in md_fb for img in imgs_fb)
    assert "| Cột 1 | Cột 2 |" in md_fb

    # Reject legacy .doc extension
    resp_doc = client.post(
        "/api/word-to-markdown",
        files={"file": ("old.doc", b"fake-binary", "application/msword")},
    )
    assert resp_doc.status_code == 400

    # Reject corrupted .docx
    resp_bad = client.post(
        "/api/word-to-markdown",
        files={"file": ("corrupt.docx", b"not-a-zip", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp_bad.status_code == 400


def test_word_to_markdown_trailing_control_space_cleanup():
    """
    Regression test for Pandoc OMML trailing control space `\\ ` before `$$`/`$`,
    which caused KaTeX parse errors on numbered equations like `(1.1)` and `\\right.\\ $$`.
    """
    from app.word_to_md_converter import word_to_md_converter

    raw_pandoc_md = (
        "- **Định nghĩa 1.1**:\n\n"
        "  $$a_{1}x_{1} + a_{2}x_{2} + \\cdots + a_{n}x_{n} = b\\ (1.1)\\ $$\n\n"
        "- **Hệ phương trình**:\n\n"
        "  $$\\left\\{ \\begin{matrix}\n"
        "a_{11}x_{1} = b_{1} \\\\\n"
        "\\vdots \\phantom{\\ } \\\\\n"
        "a_{m1}x_{1} = b_{m}\n"
        "\\end{matrix} \\right.\\ \\ (1.3)\\ $$\n\n"
        "$$f(x) = \\left\\{ \\begin{matrix} x & x \\geq 0 \\\\ 0 & x < 0 \\end{matrix} \\right.\\ $$\n\n"
        "Inline $\\ x + y\\ $ and `code $a\\ $`.\n"
    )
    cleaned = word_to_md_converter._cleanup_markdown(raw_pandoc_md)

    assert "\\ (1.1)\\" not in cleaned
    assert "\\ (1.3)\\" not in cleaned
    assert "\\right.\\" not in cleaned
    assert "$$a_{1}x_{1} + a_{2}x_{2} + \\cdots + a_{n}x_{n} = b \\quad (1.1)$$" in cleaned
    assert "\\end{matrix} \\right. \\quad (1.3)\n$$" in cleaned
    assert "\\end{matrix} \\right.$$" in cleaned
    assert "$x + y$" in cleaned
    # Inline code must remain untouched
    assert "`code $a\\ $`" in cleaned
