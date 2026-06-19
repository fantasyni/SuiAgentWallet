"""Document generation tools for SuiAgent.

This module provides tools for generating various document formats including
Word documents, Excel spreadsheets, PDFs, PowerPoint presentations, reports,
checklists, and filled templates.

Tools:
    WordGeneratorTool: Create .docx documents with headings, tables, and styling
    ExcelGeneratorTool: Create .xlsx files with sheets, formatting, and charts
    PDFGeneratorTool: Create PDF documents with reportlab
    PptxGeneratorTool: Create .pptx presentations with slides, charts, and images
    ReportGeneratorTool: Generate data-driven reports in multiple formats
    ChecklistGeneratorTool: Generate checklists from workflows/rules
    TemplateFillerTool: Fill templates using Jinja2 engine

Dependencies:
    - python-docx: Word document generation
    - openpyxl: Excel file generation
    - reportlab: PDF generation
    - python-pptx: PowerPoint generation
    - jinja2: Template rendering
    - pyyaml: YAML parsing (optional)
"""

from suiagent.tools.gen.checklist_generator import ChecklistGeneratorTool
from suiagent.tools.gen.excel_generator import ExcelGeneratorTool
from suiagent.tools.gen.pdf_generator import PDFGeneratorTool
from suiagent.tools.gen.pptx_generator import PptxGeneratorTool
from suiagent.tools.gen.report_generator import ReportGeneratorTool
from suiagent.tools.gen.style_registry import StyleRegistry, get_style_registry
from suiagent.tools.gen.template_filler import TemplateFillerTool
from suiagent.tools.gen.word_generator import WordGeneratorTool

__all__ = [
    "WordGeneratorTool",
    "ExcelGeneratorTool",
    "PDFGeneratorTool",
    "PptxGeneratorTool",
    "ReportGeneratorTool",
    "ChecklistGeneratorTool",
    "TemplateFillerTool",
    "StyleRegistry",
    "get_style_registry",
]
