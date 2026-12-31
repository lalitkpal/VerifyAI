"""Export technical evidence without copying the raw scenario or subjects."""
import csv
import io
import json
from html import escape
from textwrap import wrap

TYPES = dict(json="application/json", csv="text/csv", html="text/html", pdf="application/pdf",
             xlsx="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def rows(report):
    yield ["VerifyAI privacy readiness", report["as_of"], report["technical_gate"], "Legal review required"]
    for name, pack in report["packs"].items():
        yield [name, pack["version"], pack["phase"], pack["effective"]]
    yield ["Framework", "Control", "Reference", "Result", "Action", "Event indices"]
    for item in report["controls"]:
        yield [item[k] for k in ("framework", "control", "reference", "status", "detail")] + [
            ", ".join(map(str, item["indices"]))]
    for name in ("lineage", "providers", "applicability", "rights", "breach", "evidence"):
        yield [name]
        values = report[name]
        for k, v in (enumerate(values) if isinstance(values, list) else values.items()):
            yield [str(k), json.dumps(v, sort_keys=True)]


def render(report, fmt):
    if fmt == "json":
        return json.dumps(report, indent=2).encode()
    return render_table(rows(report), fmt, "Privacy readiness")


def render_table(records, fmt, title):
    if fmt == "csv":
        output = io.StringIO()
        csv.writer(output).writerows(records)
        return output.getvalue().encode()
    if fmt == "html":
        body = "".join("<tr>"+"".join("<td>"+escape(c)+"</td>" for c in row)+"</tr>"
                       for row in records)
        return ('<!doctype html><meta charset="utf-8"><title>'+escape(title)+'</title>'
                '<style>body{font:15px system-ui}td{padding:8px;border-bottom:1px solid #ccc}</style>'
                '<table>'+body+'</table>').encode()
    stream = io.BytesIO()
    if fmt == "xlsx":
        from openpyxl import Workbook
        book = Workbook()
        sheet = book.active
        sheet.title = "Readiness"
        for row in records:
            sheet.append(row)
        for col in "ABCDEF":
            sheet.column_dimensions[col].width = 40 if col != "E" else 60
        book.save(stream)
    elif fmt == "pdf":
        from reportlab.pdfgen.canvas import Canvas
        page = Canvas(stream, pagesize=(842, 595))
        y = 560
        for row in records:
            for line in wrap("  |  ".join(row), 120):
                if y < 36:
                    page.showPage()
                    y = 560
                page.setFont("Courier", 10)
                page.drawString(28, y, line)
                y -= 15
        page.save()
    else:
        raise ValueError("Unsupported format")
    return stream.getvalue()
