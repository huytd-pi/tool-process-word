import base64
import io
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import zipfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from docx import Document
from docx.oxml.ns import qn

from .config import settings
from .schemas import WarningItem
from .utils import extract_title_from_markdown, sanitize_base_name


@dataclass
class ExtractedImage:
    filename: str
    relative_path: str
    mime_type: str
    size: int
    data_bytes: bytes

    def to_base64(self) -> str:
        return base64.b64encode(self.data_bytes).decode("ascii")


_MIME_MAP = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".emf": "image/x-emf",
    ".wmf": "image/x-wmf",
}


def _guess_mime(filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()
    if ext in _MIME_MAP:
        return _MIME_MAP[ext]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def _ext_from_content_type(content_type: str) -> str:
    ct = (content_type or "").lower()
    if "png" in ct:
        return ".png"
    if "jpeg" in ct or "jpg" in ct:
        return ".jpg"
    if "gif" in ct:
        return ".gif"
    if "webp" in ct:
        return ".webp"
    if "svg" in ct:
        return ".svg"
    if "bmp" in ct:
        return ".bmp"
    if "tiff" in ct:
        return ".tiff"
    if "emf" in ct:
        return ".emf"
    if "wmf" in ct:
        return ".wmf"
    return ".png"


class WordToMarkdownConverter:
    """
    Converts Word (.docx) files into Markdown with extracted images placed under `images/`
    and packages them into a downloadable folder (.zip).
    """

    def convert_docx_to_markdown(
        self,
        docx_bytes: bytes,
        original_filename: str = ""
    ) -> Tuple[str, List[ExtractedImage], List[WarningItem], str]:
        if not docx_bytes:
            raise ValueError("File Word trống.")

        # Validate ZIP/DOCX container
        if not zipfile.is_zipfile(io.BytesIO(docx_bytes)):
            raise ValueError(
                "File không đúng định dạng .docx (Word 2007+). Nếu là file .doc cũ, vui lòng lưu lại dưới dạng .docx trước khi chuyển đổi."
            )

        warnings: List[WarningItem] = []
        raw_base = os.path.splitext(os.path.basename(original_filename or ""))[0]

        temp_dir = tempfile.mkdtemp(prefix="docx2md_")
        try:
            input_path = os.path.join(temp_dir, "input.docx")
            with open(input_path, "wb") as f:
                f.write(docx_bytes)

            md_text = ""
            used_fallback = False

            pandoc_bin = settings.get_pandoc_bin()
            pandoc_available = bool(shutil.which(pandoc_bin) or os.path.exists(pandoc_bin))

            if pandoc_available:
                try:
                    md_text = self._run_pandoc_docx_to_md(pandoc_bin, temp_dir)
                except Exception as exc:
                    warnings.append(WarningItem(
                        type="pandoc_fallback",
                        message=f"Pandoc gặp lỗi ({str(exc)}), đã chuyển sang bộ trích xuất python-docx cục bộ."
                    ))
                    used_fallback = True
            else:
                warnings.append(WarningItem(
                    type="pandoc_not_available",
                    message="Không tìm thấy Pandoc, đã dùng bộ trích xuất python-docx cục bộ (công thức OMML có thể không được chuyển sang LaTeX)."
                ))
                used_fallback = True

            if used_fallback:
                md_text, images = self._fallback_python_docx_to_md(docx_bytes, warnings)
            else:
                md_text, images = self._postprocess_pandoc_output(md_text, temp_dir)

            md_text = self._cleanup_markdown(md_text)

            title_candidate = raw_base or extract_title_from_markdown(md_text)
            folder_name = sanitize_base_name(title_candidate, "Tai_Lieu_Markdown")

            return md_text, images, warnings, folder_name
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def _run_pandoc_docx_to_md(self, pandoc_bin: str, temp_dir: str) -> str:
        cmd = [
            pandoc_bin,
            "input.docx",
            "-f", "docx",
            "-t", "markdown+tex_math_dollars+pipe_tables-simple_tables-multiline_tables-grid_tables-header_attributes-bracketed_spans-fenced_divs-native_divs-native_spans",
            "--wrap=none",
            "--extract-media=.",
        ]
        process = subprocess.run(
            cmd,
            cwd=temp_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if process.returncode != 0:
            raise RuntimeError(process.stderr.strip() or f"Exit code {process.returncode}")
        return process.stdout

    def _postprocess_pandoc_output(
        self, md_text: str, temp_dir: str
    ) -> Tuple[str, List[ExtractedImage]]:
        # 1. Convert any HTML <figure> or <img> emitted by Pandoc to markdown image syntax
        def replace_figure(match: re.Match) -> str:
            block = match.group(0)
            src_m = re.search(r'src=["\']([^"\']+)["\']', block)
            alt_m = re.search(r'alt=["\']([^"\']*)["\']', block)
            if not src_m:
                return block
            src = src_m.group(1)
            alt = alt_m.group(1) if alt_m else ""
            return f"![{alt}]({src})"

        text = re.sub(r"<figure>[\s\S]*?</figure>", replace_figure, md_text)
        text = re.sub(r"<img\b[^>]*?>", replace_figure, text)

        # 2. Index all extracted media files inside temp_dir (excluding input.docx)
        disk_files: Dict[str, str] = {}
        for root, _, files in os.walk(temp_dir):
            for fname in files:
                full_path = os.path.join(root, fname)
                rel_from_tmp = os.path.relpath(full_path, temp_dir).replace(os.sep, "/")
                if rel_from_tmp == "input.docx":
                    continue
                disk_files[rel_from_tmp] = full_path

        # 3. Rewrite markdown image links `![alt](path){attrs}` -> `![alt](images/image_N.ext)`
        path_mapping: Dict[str, ExtractedImage] = {}
        extracted_images: List[ExtractedImage] = []
        img_counter = 1

        def resolve_disk_file(raw_src: str) -> Optional[str]:
            decoded = urllib.parse.unquote(raw_src.strip())
            norm = decoded.replace("\\", "/")
            if norm.startswith("./"):
                norm = norm[2:]
            if norm in disk_files:
                return disk_files[norm]
            # Try matching absolute path inside temp_dir
            if os.path.isabs(decoded) and os.path.exists(decoded):
                return decoded
            # Try suffix match by filename
            base = os.path.basename(norm)
            for rel, full in disk_files.items():
                if os.path.basename(rel) == base:
                    return full
            return None

        img_pattern = re.compile(r"!\[([^\]]*)\]\(([^)\n]+)\)(?:\{[^}\n]*\})?")

        def replace_md_image(match: re.Match) -> str:
            nonlocal img_counter
            alt = match.group(1)
            raw_src = match.group(2).strip()
            # Strip optional markdown title `"title"` after path
            src_path = raw_src
            title_part = ""
            title_m = re.match(r'^([^\s]+)\s+(".*")$', raw_src)
            if title_m:
                src_path = title_m.group(1)
                title_part = f" {title_m.group(2)}"

            full_path = resolve_disk_file(src_path)
            if not full_path or not os.path.isfile(full_path):
                return f"![{alt}]({src_path}{title_part})"

            norm_key = os.path.abspath(full_path)
            if norm_key not in path_mapping:
                ext = os.path.splitext(full_path)[1].lower() or ".png"
                new_filename = f"image_{img_counter}{ext}"
                img_counter += 1
                rel_path = f"images/{new_filename}"
                with open(full_path, "rb") as f:
                    data_bytes = f.read()
                img_obj = ExtractedImage(
                    filename=new_filename,
                    relative_path=rel_path,
                    mime_type=_guess_mime(new_filename),
                    size=len(data_bytes),
                    data_bytes=data_bytes,
                )
                path_mapping[norm_key] = img_obj
                extracted_images.append(img_obj)

            mapped = path_mapping[norm_key]
            return f"![{alt}]({mapped.relative_path}{title_part})"

        text = img_pattern.sub(replace_md_image, text)
        return text, extracted_images

    def _fallback_python_docx_to_md(
        self, docx_bytes: bytes, warnings: List[WarningItem]
    ) -> Tuple[str, List[ExtractedImage]]:
        doc = Document(io.BytesIO(docx_bytes))
        lines: List[str] = []
        extracted_images: List[ExtractedImage] = []
        rId_to_image: Dict[str, ExtractedImage] = {}
        img_counter = 1

        def register_rel_image(r_id: str) -> Optional[ExtractedImage]:
            nonlocal img_counter
            if not r_id:
                return None
            if r_id in rId_to_image:
                return rId_to_image[r_id]
            rel = doc.part.rels.get(r_id)
            if not rel or not hasattr(rel, "target_part"):
                return None
            part = rel.target_part
            content_type = getattr(part, "content_type", "")
            if not content_type.startswith("image/"):
                return None
            partname = str(getattr(part, "partname", ""))
            ext = os.path.splitext(partname)[1].lower() or _ext_from_content_type(content_type)
            filename = f"image_{img_counter}{ext}"
            img_counter += 1
            data_bytes = part.blob
            img_obj = ExtractedImage(
                filename=filename,
                relative_path=f"images/{filename}",
                mime_type=_guess_mime(filename),
                size=len(data_bytes),
                data_bytes=data_bytes,
            )
            rId_to_image[r_id] = img_obj
            extracted_images.append(img_obj)
            return img_obj

        def extract_paragraph_markdown(p) -> str:
            parts: List[str] = []
            for run in p.runs:
                # Check embedded drawings/images inside run XML
                blips = run._element.findall(f".//{qn('a:blip')}")
                imagedatas = run._element.findall(".//{urn:schemas-microsoft-com:vml}imagedata")
                for blip in blips:
                    r_id = blip.get(qn("r:embed"))
                    img_obj = register_rel_image(r_id)
                    if img_obj:
                        parts.append(f"![]({img_obj.relative_path})")
                for imd in imagedatas:
                    r_id = imd.get(qn("r:id"))
                    img_obj = register_rel_image(r_id)
                    if img_obj:
                        parts.append(f"![]({img_obj.relative_path})")

                txt = run.text or ""
                if not txt:
                    continue
                if run.bold and run.italic:
                    parts.append(f"***{txt}***")
                elif run.bold:
                    parts.append(f"**{txt}**")
                elif run.italic:
                    parts.append(f"*{txt}*")
                else:
                    parts.append(txt)

            content = "".join(parts).strip()
            if not content:
                return ""

            style_name = (p.style.name or "").lower() if p.style else ""
            if style_name.startswith("heading "):
                try:
                    lvl = max(1, min(6, int(style_name.split()[-1])))
                    return f"{'#' * lvl} {content}"
                except ValueError:
                    pass
            elif style_name == "title":
                return f"# {content}"
            elif "bullet" in style_name:
                return f"- {content}"
            elif "number" in style_name:
                return f"1. {content}"
            elif p._p.pPr is not None and p._p.pPr.numPr is not None:
                return f"- {content}"

            return content

        # Map XML elements back to python-docx wrappers in document order
        para_map = {p._element: p for p in doc.paragraphs}
        table_map = {t._element: t for t in doc.tables}

        for child in doc.element.body:
            if child in para_map:
                md_line = extract_paragraph_markdown(para_map[child])
                if md_line:
                    lines.append(md_line)
                    lines.append("")
            elif child in table_map:
                tbl = table_map[child]
                rows_data: List[List[str]] = []
                for row in tbl.rows:
                    cells = [
                        re.sub(r"\s+", " ", cell.text).strip().replace("|", "\\|")
                        for cell in row.cells
                    ]
                    rows_data.append(cells)
                if rows_data:
                    col_count = max(len(r) for r in rows_data)
                    padded = [r + [""] * (col_count - len(r)) for r in rows_data]
                    lines.append("| " + " | ".join(padded[0]) + " |")
                    lines.append("| " + " | ".join(["---"] * col_count) + " |")
                    for r in padded[1:]:
                        lines.append("| " + " | ".join(r) + " |")
                    lines.append("")

        return "\n".join(lines), extracted_images

    @staticmethod
    def _clean_math_expression(expr: str, is_display: bool = False) -> str:
        s = expr.strip()
        if not s:
            return s

        # Strip leading LaTeX control spaces `\ ` emitted by Pandoc from OMML spaces
        while True:
            updated = re.sub(r"^(?<!\\)\\[ \t]+", "", s).lstrip()
            if updated == s:
                break
            s = updated

        # Strip trailing dangling single backslash (odd trailing backslashes left after trimming `\ `)
        while True:
            s = s.rstrip()
            trailing_bs = len(s) - len(s.rstrip("\\"))
            if trailing_bs % 2 == 1:
                s = s[:-1]
            else:
                break

        if is_display:
            # Normalize Pandoc control-space padding before equation numbers: `= b\ \ (1.1)` -> `= b \quad (1.1)`
            s = re.sub(
                r"(?:\s*(?<!\\)\\[ \t]+)+(\(\d+(?:\.\d+)*[a-zA-Z]?\))$",
                r" \\quad \1",
                s,
            )

        return s.strip()

    def _cleanup_markdown(self, md_text: str) -> str:
        text = md_text.replace("\r\n", "\n").replace("\r", "\n")
        text = text.replace("\u200b", "")

        # Shield fenced code blocks and inline code before normalizing math delimiters
        code_shield: Dict[str, str] = {}
        shield_idx = 0

        def _shield(match: re.Match) -> str:
            nonlocal shield_idx
            token = f"__W2M_CODE_SHIELD_{shield_idx}__"
            shield_idx += 1
            code_shield[token] = match.group(0)
            return token

        text = re.sub(r"```[\s\S]*?```", _shield, text)
        text = re.sub(r"`[^`\n]+`", _shield, text)

        # Clean display math $$ ... $$
        def _fix_display_math(match: re.Match) -> str:
            cleaned = self._clean_math_expression(match.group(1), is_display=True)
            if not cleaned:
                return ""
            if "\n" in cleaned:
                return f"$$\n{cleaned}\n$$"
            return f"$${cleaned}$$"

        text = re.sub(r"(?<!\\)\$\$([\s\S]*?)(?<!\\)\$\$", _fix_display_math, text)

        # Clean inline math $ ... $ (without crossing $$)
        def _fix_inline_math(match: re.Match) -> str:
            cleaned = self._clean_math_expression(match.group(1), is_display=False)
            if not cleaned:
                return ""
            return f"${cleaned}$"

        text = re.sub(r"(?<![\\$])\$(?!\$)([^$\n]+?)(?<![\\$])\$(?!\$)", _fix_inline_math, text)

        # Restore shielded code blocks
        for token, original in code_shield.items():
            text = text.replace(token, original)

        # Collapse 3+ blank lines to 2
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip() + "\n" if text.strip() else ""

    def build_markdown_zip(
        self,
        folder_name: str,
        markdown_text: str,
        images: List[Dict[str, str]],
    ) -> Tuple[bytes, str]:
        """
        Builds a ZIP archive containing a single root folder `<folder_name>/`
        with `<folder_name>.md` and any referenced images inside `<folder_name>/...`.
        """
        safe_folder = sanitize_base_name(folder_name, "Tai_Lieu_Markdown")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            md_arcname = f"{safe_folder}/{safe_folder}.md"
            zf.writestr(md_arcname, (markdown_text or "").encode("utf-8"))

            for img in images:
                rel_path = (img.get("relative_path") or "").replace("\\", "/").lstrip("/")
                if not rel_path or ".." in rel_path.split("/"):
                    continue
                b64_data = img.get("data_base64") or ""
                try:
                    raw_bytes = base64.b64decode(b64_data)
                except Exception:
                    continue
                zf.writestr(f"{safe_folder}/{rel_path}", raw_bytes)

        return buf.getvalue(), f"{safe_folder}.zip"


word_to_md_converter = WordToMarkdownConverter()
