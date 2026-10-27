"""Safe, bounded parsing for files attached to a design-assistant request."""
import base64
import csv
import hashlib
import io
import json
import os
import re
import shutil
import warnings
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from uuid import uuid4

import openpyxl
import yaml
from openpyxl.utils import get_column_letter
from PIL import Image, UnidentifiedImageError
from docx import Document
from pptx import Presentation
from pypdf import PdfReader

from .store import DesignError

MAX_ATTACHMENT_COUNT = 5
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENT_TOTAL_BYTES = 20 * 1024 * 1024
MAX_ATTACHMENT_TEXT_CHARS = 40_000
MAX_ATTACHMENT_CONTEXT_CHARS = 100_000
MAX_ATTACHMENT_IMAGE_PIXELS = 40_000_000
ALLOWED_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif",
    ".pdf", ".docx", ".pptx", ".xlsx",
    ".csv", ".json", ".xml", ".yaml", ".yml", ".txt", ".md", ".html", ".htm",
}
IMAGE_MIME_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}
_BUNDLE_ID = re.compile(r"^[0-9a-f]{32}$")


def _display_name(filename: str) -> str:
    name = Path(filename.replace("\\", "/")).name
    name = "".join(character for character in name if character.isprintable())[:160]
    if not name or name in (".", ".."):
        raise DesignError("invalid_attachment", "附件文件名无效", 422)
    if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise DesignError("unsupported_attachment", f"暂不支持附件格式：{Path(name).suffix or '无扩展名'}", 415)
    return name


def _check_zip(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            items = archive.infolist()
            total = sum(item.file_size for item in items)
            if len(items) > 4096 or total > 100 * 1024 * 1024:
                raise DesignError("attachment_too_complex", "Office 文件解压后的内容过大", 413)
            if any(item.file_size > 2 * 1024 * 1024 and item.compress_size == 0
                   or item.compress_size and item.file_size / item.compress_size > 200 for item in items):
                raise DesignError("attachment_too_complex", "Office 文件压缩比例异常", 422)
    except zipfile.BadZipFile:
        raise DesignError("invalid_attachment", "Office 文件内容无效", 422) from None


def _limited(text: str) -> tuple[str, bool]:
    if len(text) <= MAX_ATTACHMENT_TEXT_CHARS:
        return text, False
    return text[:MAX_ATTACHMENT_TEXT_CHARS] + "\n[内容过长，后续部分未发送给模型]", True


def _cell_value(value) -> str:
    if value is None:
        return ""
    return str(value).replace("\r\n", "\n")


def _xlsx_text(data: bytes, filename: str) -> str:
    try:
        formulas = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=False)
        values = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        chunks = [f"Excel 参数文件：{filename}"]
        cell_count = 0
        for sheet in formulas.worksheets:
            value_sheet = values[sheet.title]
            if (sheet.max_row or 0) > 10_000 or (sheet.max_column or 0) > 1_000:
                raise DesignError("attachment_too_complex", f"工作表 {sheet.title} 行列数超过限制", 413)
            chunks.append(f"\n工作表：{sheet.title}")
            for row_index, (row, value_row) in enumerate(zip(sheet.iter_rows(), value_sheet.iter_rows()), 1):
                for column_index, (cell, value_cell) in enumerate(zip(row, value_row), 1):
                    formula = cell.value if cell.data_type == "f" else None
                    value = value_cell.value
                    if formula is None and value is None:
                        continue
                    coordinate = f"{get_column_letter(column_index)}{row_index}"
                    detail = f"{sheet.title}!{coordinate}: {_cell_value(value)}"
                    if formula is not None:
                        detail += f" (公式: {_cell_value(formula)})"
                    chunks.append(detail)
                    cell_count += 1
                    if cell_count >= 20_000:
                        chunks.append("\n[单元格数量达到上限，其余内容未发送给模型]")
                        return "\n".join(chunks)
        return "\n".join(chunks)
    except Exception as exc:
        if isinstance(exc, DesignError):
            raise
        raise DesignError("attachment_parse_failed", f"无法读取 Excel 附件 {filename}", 422) from None
    finally:
        for workbook in (locals().get("formulas"), locals().get("values")):
            if workbook is not None:
                workbook.close()


def _csv_text(data: bytes, filename: str) -> str:
    try:
        source = data.decode("utf-8-sig")
        rows = csv.reader(io.StringIO(source), strict=True)
        output = [f"CSV 参数文件：{filename}"]
        for index, row in enumerate(rows, 1):
            if len(row) > 1000:
                raise DesignError("attachment_too_complex", "CSV 单行列数过多", 422)
            output.append(f"第 {index} 行：" + json.dumps(row, ensure_ascii=False))
            if index >= 20_000:
                output.append("[行数达到上限，其余内容未发送给模型]")
                break
        return "\n".join(output)
    except UnicodeDecodeError:
        raise DesignError("attachment_encoding", f"CSV 附件 {filename} 必须使用 UTF-8 编码", 422) from None
    except csv.Error:
        raise DesignError("attachment_parse_failed", f"无法读取 CSV 附件 {filename}", 422) from None


def _pdf_text(data: bytes, filename: str) -> str:
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise DesignError("attachment_encrypted", f"PDF 附件 {filename} 有密码保护", 422)
        if len(reader.pages) > 200:
            raise DesignError("attachment_too_complex", "PDF 页数不能超过 200 页", 413)
        pages = []
        for index, page in enumerate(reader.pages, 1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(f"\n第 {index} 页：\n{text}")
        if not pages:
            raise DesignError("attachment_ocr_required", f"PDF 附件 {filename} 没有可提取的文字；请另存为图片后上传", 422)
        return f"PDF 参数文件：{filename}\n" + "\n".join(pages)
    except DesignError:
        raise
    except Exception:
        raise DesignError("attachment_parse_failed", f"无法读取 PDF 附件 {filename}", 422) from None


def _docx_text(data: bytes, filename: str) -> str:
    _check_zip(data)
    try:
        document = Document(io.BytesIO(data))
        output = [f"Word 文件：{filename}"]
        for index, paragraph in enumerate(document.paragraphs, 1):
            if paragraph.text.strip():
                output.append(f"段落 {index}：{paragraph.text.strip()}")
        for table_index, table in enumerate(document.tables, 1):
            output.append(f"\n表格 {table_index}：")
            for row_index, row in enumerate(table.rows, 1):
                output.append(f"第 {row_index} 行：" + json.dumps([cell.text for cell in row.cells], ensure_ascii=False))
        return "\n".join(output)
    except Exception:
        raise DesignError("attachment_parse_failed", f"无法读取 Word 附件 {filename}", 422) from None


def _pptx_text(data: bytes, filename: str) -> str:
    _check_zip(data)
    try:
        presentation = Presentation(io.BytesIO(data))
        if len(presentation.slides) > 200:
            raise DesignError("attachment_too_complex", "PowerPoint 页数不能超过 200 页", 413)
        output = [f"PowerPoint 文件：{filename}"]
        for slide_index, slide in enumerate(presentation.slides, 1):
            output.append(f"\n第 {slide_index} 页：")
            for shape_index, shape in enumerate(slide.shapes, 1):
                if shape.has_text_frame and shape.text.strip():
                    output.append(f"文本框 {shape_index}：{shape.text.strip()}")
                if shape.has_table:
                    for row_index, row in enumerate(shape.table.rows, 1):
                        output.append(f"表格 {shape_index} 第 {row_index} 行：" + json.dumps(
                            [cell.text for cell in row.cells], ensure_ascii=False))
        return "\n".join(output)
    except DesignError:
        raise
    except Exception:
        raise DesignError("attachment_parse_failed", f"无法读取 PowerPoint 附件 {filename}", 422) from None


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.hidden += 1
        elif not self.hidden and tag in ("br", "p", "div", "li", "tr", "h1", "h2", "h3"):
            self.parts.append("\n")
        elif not self.hidden and tag in ("td", "th"):
            self.parts.append("\t")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.hidden:
            self.hidden -= 1
        elif not self.hidden and tag in ("p", "div", "li", "tr", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _parse_text_attachment(filename: str, data: bytes) -> str:
    extension = Path(filename).suffix.lower()
    if extension == ".xlsx":
        _check_zip(data)
        return _xlsx_text(data, filename)
    if extension == ".csv":
        return _csv_text(data, filename)
    if extension in (".json", ".yaml", ".yml"):
        try:
            source = data.decode("utf-8-sig")
            if extension == ".json":
                source = json.dumps(json.loads(source), ensure_ascii=False, indent=2, allow_nan=False)
            else:
                source = yaml.safe_dump(yaml.safe_load(source), allow_unicode=True, sort_keys=False)
            return f"文件：{filename}\n{source}"
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, yaml.YAMLError):
            raise DesignError("attachment_parse_failed", f"无法读取参数文件 {filename}", 422) from None
    if extension in (".txt", ".md", ".xml"):
        try:
            return f"文件：{filename}\n{data.decode('utf-8-sig')}"
        except UnicodeDecodeError:
            raise DesignError("attachment_encoding", f"附件 {filename} 必须使用 UTF-8 编码", 422) from None
    if extension == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise DesignError("invalid_attachment", f"PDF 附件 {filename} 内容无效", 422)
        return _pdf_text(data, filename)
    if extension == ".docx":
        return _docx_text(data, filename)
    if extension == ".pptx":
        return _pptx_text(data, filename)
    if extension in (".html", ".htm"):
        try:
            parser = _HTMLText()
            parser.feed(data.decode("utf-8-sig"))
            return f"HTML 文件：{filename}\n{''.join(parser.parts).strip()}"
        except (UnicodeDecodeError, ValueError):
            raise DesignError("attachment_parse_failed", f"无法读取 HTML 附件 {filename}", 422) from None
    raise DesignError("unsupported_attachment", f"暂不支持附件格式：{extension}", 415)


def _image_info(filename: str, data: bytes) -> tuple[str, int, int]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            mime = IMAGE_MIME_TYPES.get(image.format or "")
            width, height = image.size
            animated = mime == "image/gif" and getattr(image, "n_frames", 1) > 1
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise DesignError("invalid_attachment", f"图片附件 {filename} 内容无效或尺寸过大", 422) from None
    if not mime or width * height > MAX_ATTACHMENT_IMAGE_PIXELS:
        raise DesignError("invalid_attachment", f"图片附件 {filename} 格式不受支持或尺寸过大", 422)
    if animated:
        raise DesignError("unsupported_attachment", f"图片附件 {filename} 是动图；请截取静态帧后上传", 415)
    suffix = Path(filename).suffix.lower()
    if suffix == ".jpg":
        suffix = ".jpeg"
    if suffix not in {".png", ".jpeg", ".webp", ".gif"}:
        raise DesignError("invalid_attachment", f"图片扩展名与内容不匹配：{filename}", 422)
    return mime, width, height


def create_attachment_bundle(data_dir: Path, uploads: list[tuple[str, bytes]]) -> tuple[str, list[dict]]:
    if not uploads or len(uploads) > MAX_ATTACHMENT_COUNT:
        raise DesignError("invalid_attachment_count", f"一次最多上传 {MAX_ATTACHMENT_COUNT} 个附件", 422)
    if sum(len(content) for _, content in uploads) > MAX_ATTACHMENT_TOTAL_BYTES:
        raise DesignError("attachment_too_large", "附件总大小不能超过 20 MiB", 413)
    root = data_dir / "agent-attachments"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    bundle_id = uuid4().hex
    directory = root / bundle_id
    directory.mkdir(mode=0o700)
    attachments, extracted_chars = [], 0
    try:
        for index, (original_name, content) in enumerate(uploads):
            if not content or len(content) > MAX_ATTACHMENT_BYTES:
                raise DesignError("attachment_too_large", "每个附件必须非空且不能超过 10 MiB", 413)
            filename = _display_name(original_name)
            extension = Path(filename).suffix.lower()
            record = {
                "filename": filename,
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
            if extension in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                mime, width, height = _image_info(filename, content)
                image_file = f"image-{index}{extension}"
                fd = os.open(directory / image_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(content)
                record.update({"kind": "image", "mime_type": mime, "width": width, "height": height,
                               "image_file": image_file})
            else:
                text, truncated = _limited(_parse_text_attachment(filename, content))
                remaining = max(0, MAX_ATTACHMENT_CONTEXT_CHARS - extracted_chars)
                if len(text) > remaining:
                    text = text[:remaining] + "\n[附件文本达到总长度限制，其余内容未发送给模型]"
                    truncated = True
                extracted_chars += len(text)
                record.update({"kind": "text", "text": text, "truncated": truncated})
            attachments.append(record)
        manifest = {"bundle_id": bundle_id, "attachments": attachments}
        manifest_path = directory / "manifest.json"
        fd = os.open(manifest_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(manifest, stream, ensure_ascii=False, allow_nan=False)
        return bundle_id, attachments
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise


def load_attachment_bundle(data_dir: Path, bundle_id: str) -> dict:
    if not _BUNDLE_ID.fullmatch(bundle_id):
        raise DesignError("invalid_attachment_bundle", "附件任务引用无效", 500)
    root = (data_dir / "agent-attachments").resolve()
    directory = (root / bundle_id).resolve()
    if root not in directory.parents:
        raise DesignError("invalid_attachment_bundle", "附件路径无效", 500)
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("bundle_id") != bundle_id or not isinstance(manifest.get("attachments"), list):
            raise ValueError
        for attachment in manifest["attachments"]:
            if attachment.get("kind") == "image":
                image_file = attachment.get("image_file", "")
                if not re.fullmatch(r"image-[0-4]\.(?:png|jpeg|jpg|webp|gif)", image_file):
                    raise ValueError
                path = directory / image_file
                content = path.read_bytes()
                if hashlib.sha256(content).hexdigest() != attachment.get("sha256"):
                    raise ValueError
                attachment["data_uri"] = f"data:{attachment['mime_type']};base64,{base64.b64encode(content).decode('ascii')}"
            elif attachment.get("kind") != "text" or not isinstance(attachment.get("text"), str):
                raise ValueError
        return manifest
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise DesignError("invalid_attachment_bundle", "附件无法读取或完整性校验失败", 500) from None


def remove_attachment_bundle(data_dir: Path, bundle_id: str | None) -> None:
    if isinstance(bundle_id, str) and _BUNDLE_ID.fullmatch(bundle_id):
        shutil.rmtree(data_dir / "agent-attachments" / bundle_id, ignore_errors=True)
