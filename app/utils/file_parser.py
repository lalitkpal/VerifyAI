import csv
import io
import openpyxl
from zipfile import ZipFile
from defusedxml import ElementTree
from typing import List, Dict, Any

def parse_csv_data(content: str) -> List[Dict[str, Any]]:
    """
    Parses CSV content and extracts test cases.
    Looks for headers like prompt, message, and expected_output.
    """
    f = io.StringIO(content)
    reader = csv.DictReader(f)
    headers = reader.fieldnames
    if not headers:
        # Fallback if empty
        return []
        
    # Helper to find header match
    def find_header(keys: List[str], default: str) -> str:
        for k in keys:
            for h in headers:
                if h.lower().strip() == k:
                    return h
        return default

    prompt_col = find_header(["prompt", "input", "question"], "prompt")
    message_col = find_header(["message", "output", "response", "generated_text", "generated"], "message")
    expected_col = find_header(["expected_output", "expected", "reference", "target"], "expected_output")

    rows = []
    if len(headers) > 64:
        raise ValueError("Too many columns")
    for index, row in enumerate(reader):
        if index >= 1000 or None in row:
            raise ValueError("Invalid CSV dimensions")
        prompt = row.get(prompt_col, "").strip() if prompt_col in row and row[prompt_col] else ""
        message = row.get(message_col, "").strip() if message_col in row and row[message_col] else ""
        expected = row.get(expected_col, "").strip() if expected_col in row and row[expected_col] else ""
        
        # Fallback to column position if column mapping wasn't found but columns exist
        vals = list(row.values())
        if not prompt and len(vals) > 0:
            prompt = str(vals[0] or "").strip()
        if not message and len(vals) > 1:
            message = str(vals[1] or "").strip()
        if not expected and len(vals) > 2:
            expected = str(vals[2] or "").strip()
            
        if prompt and message:
            rows.append({
                "prompt": prompt,
                "message": message,
                "expected_output": expected or None
            })
    return rows

def parse_excel_data(file_bytes: bytes) -> List[Dict[str, Any]]:
    """Reject oversized archives, macros, external relationships and formulas."""
    with ZipFile(io.BytesIO(file_bytes)) as archive:
        entries = archive.infolist()
        if len(entries) > 128 or sum(e.file_size for e in entries) > 16 * 1024**2:
            raise ValueError("Workbook too large")
        if len(set(archive.namelist())) != len(entries):
            raise ValueError("Duplicate archive member")
        for entry in entries:
            name = entry.filename.lower()
            if name.endswith(".bin") or "externallinks/" in name:
                raise ValueError("Active workbook")
            if name.endswith((".xml", ".rels")):
                with archive.open(entry) as stream:
                    for _, node in ElementTree.iterparse(stream, forbid_dtd=True):
                        if node.tag.rsplit("}", 1)[-1] == "f" or node.get("TargetMode") == "External":
                            raise ValueError("Active workbook")
                        node.clear()
    workbook = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, keep_links=False)
    try:
        sheet = workbook.active
        if not sheet.max_row or not sheet.max_column or sheet.max_row > 1001 or sheet.max_column > 64:
            raise ValueError("Invalid workbook dimensions")
        text = io.StringIO()
        writer = csv.writer(text)
        for row in sheet.iter_rows(values_only=True):
            if any(value is not None for value in row):
                writer.writerow(row)
            if text.tell() > 4 * 1024**2:
                raise ValueError("Expanded worksheet too large")
        return parse_csv_data(text.getvalue())
    finally:
        workbook.close()


def parse_upload(name, content):
    if len(content) > 4 * 1024**2 or not content:
        raise ValueError("Invalid upload size")
    if name.lower().endswith(".csv") and b"\x00" not in content:
        return parse_csv_data(content.decode("utf-8-sig"))
    if name.lower().endswith(".xlsx"):
        return parse_excel_data(content)
    raise ValueError("Unsupported upload")
