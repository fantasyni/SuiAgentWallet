"""Document processing tools for SuiAgent.

This module provides tools for reading and processing various document formats:
- PDF files (PyMuPDF)
- Word documents (python-docx)
- Excel spreadsheets (openpyxl)
- Image OCR (PaddleOCR)
- Document classification (rule-based and LLM)
- CSV/TSV processing
- Markdown parsing and conversion
- HTML extraction and conversion
- Config files (JSON/YAML/TOML)
- Archive management (zip/tar)
- Text file processing with encoding detection
"""

from suiagent.tools.doc.archive_manager import ArchiveManagerTool
from suiagent.tools.doc.config_file_tool import ConfigFileTool
from suiagent.tools.doc.csv_processor import CSVProcessorTool
from suiagent.tools.doc.doc_classifier import DocClassifierTool
from suiagent.tools.doc.excel_reader import ExcelReaderTool
from suiagent.tools.doc.html_processor import HTMLProcessorTool
from suiagent.tools.doc.image_ocr import ImageOCRTool
from suiagent.tools.doc.markdown_processor import MarkdownProcessorTool
from suiagent.tools.doc.pdf_reader import PDFReaderTool
from suiagent.tools.doc.text_processor import TextFileProcessorTool
from suiagent.tools.doc.word_reader import WordReaderTool

__all__ = [
    "PDFReaderTool",
    "WordReaderTool",
    "ExcelReaderTool",
    "ImageOCRTool",
    "DocClassifierTool",
    "CSVProcessorTool",
    "MarkdownProcessorTool",
    "HTMLProcessorTool",
    "ConfigFileTool",
    "ArchiveManagerTool",
    "TextFileProcessorTool",
]
