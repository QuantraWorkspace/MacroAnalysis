"""Portable Excel/PDF reports from saved event research. Never generates research."""
from config import EXPORT_COLORS
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from threading import Lock
from urllib.parse import urlparse
from xml.sax.saxutils import escape as xml_escape
import argparse
import base64
import json
import math
import re
import sys
import textwrap

import economic_calendar as calendar_service

from config import ROOT
MIME = {'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'pdf': 'application/pdf'}
FONT_LOCK = Lock()


def text(value):
    if value is None:
        return ''
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(value)).strip()


def safe_url(value):
    try:
        url = urlparse(text(value))
        return url.scheme == 'https' and bool(url.hostname) and not url.username and not url.password
    except ValueError:
        return False


def outcome_tone(value):
    verdict = re.sub(r'^[\s*`"\'\[\]-]+', '', text(value)).lower()
    if (re.match(r'(partially|partly|mostly|mixed|directionally|close|insufficient|unknown|unverified|pending)\b', verdict)
            or re.match(r'(accurate|correct|right|matched)\s+(but|only|directionally|in direction)\b', verdict)):
        return 'unclear'
    if re.match(r"(inaccurate|incorrect|wrong|missed|failed|not (accurate|correct|right|matched)|did not match|didn't match)\b", verdict):
        return 'incorrect'
    if re.match(r'(accurate|correct|right|matched|exact match|exactly matched|on target|successful)\b', verdict):
        return 'correct'
    return 'unclear'


def displayed_time(value):
    try:
        when = datetime.fromisoformat(value)
        if when.tzinfo is not None:
            return when.astimezone(timezone.utc).strftime('%d %b %Y, %H:%M UTC')
    except (ValueError, TypeError):
        pass
    return text(value) or 'Not recorded'


def snapshot(event_id):
    # research_path validates the ID before either a path or database lookup.
    calendar_service.research_path(event_id)
    saved = calendar_service.saved_report(event_id)
    if not isinstance(saved, dict) or not any(saved.get(key) for key in ('blocks', 'text', 'summary', 'prediction', 'predictedValue', 'actualValue')):
        raise ValueError('Generate an analysis for this event before exporting it.')
    event = dict(saved.get('event') or {})
    try:
        from database import get_calendar_events
        row = next((row for row in get_calendar_events() if row['id'] == event_id), None)
        if row:
            event.update(row)
    except Exception:
        pass
    cached = calendar_service.read_json(calendar_service.CACHE / 'calendar.json', {})
    row = next((row for row in cached.get('events', []) if row.get('id') == event_id), None)
    if row:
        event.update(row)
    event['id'] = event_id
    blocks = [dict(kind='heading' if row.get('kind') == 'heading' else 'paragraph',
                   text=text(row.get('text')), citations=row.get('citations', []))
              for row in saved.get('blocks', []) if isinstance(row, dict) and text(row.get('text'))]
    if not blocks:
        fallback = text(saved.get('text') or saved.get('summary') or saved.get('prediction'))
        if fallback:
            blocks = [dict(kind='heading', text='Analysis', citations=[]),
                      dict(kind='paragraph', text=fallback, citations=[])]
    why = text(saved.get('whyWrong'))
    if why and not any(why == row['text'] for row in blocks):
        # Structured-only reports still retain their outcome explanation.
        if not any(row['kind'] == 'heading' and re.search(r'why.*(?:wrong|right)', row['text'], re.I) for row in blocks):
            blocks.extend([dict(kind='heading', text='Prediction outcome explanation', citations=[]),
                           dict(kind='paragraph', text=why, citations=[])])
    grounded = saved.get('evidenceVersion') == 1 and saved.get('groundingStatus') == 'grounded'
    crawl_used = bool(saved.get('crawlUsed')) or any(
        isinstance(s, dict) and s.get('evidence') == 'crawled source' for s in (saved.get('sources') or [])
    )
    grounded_label = 'Crawled source reference' if crawl_used else 'Search-grounded reference'
    sources = []
    for group, rows in [(grounded_label if grounded else 'Background reading', saved.get('sources') or []),
                        ('Background reading', saved.get('backgroundSources') or [])]:
        for source in rows:
            if not isinstance(source, dict) or not safe_url(source.get('url')):
                continue
            sources.append(dict(kind=group, id=source.get('id'), title=text(source.get('title') or source['url']), url=source['url']))
    valid_ids = {str(row['id']) for row in sources if row['kind'] == grounded_label}
    for row in blocks:
        ids = row['citations'] if isinstance(row['citations'], list) else []
        row['citations'] = [str(value) for value in ids if str(value) in valid_ids] if grounded else []
    outcome = text(saved.get('predictionOutcome')) or calendar_service.extract_prediction_outcome('', saved.get('blocks', [])) or ''
    prediction = text(saved.get('predictedValue')) or calendar_service.extract_exact_prediction('', saved.get('blocks', [])) or ''
    actual = text(event.get('actual'))
    research_actual = text(saved.get('actualValue')) or calendar_service.extract_actual_value('', saved.get('blocks', [])) or ''
    fields = [
        ('Currency', text(event.get('currency') or 'USD')),
        ('Scheduled release', displayed_time(event.get('date'))),
        ('Impact', text(event.get('impact')) or 'Not recorded'),
        ('Analysis type', 'Post-release review' if saved.get('isPostRelease') else 'Pre-release analysis'),
        ('Analysis generated', displayed_time(saved.get('generatedAt'))),
        ('Previous', text(event.get('previous')) or 'Not available'),
        ('Consensus', text(event.get('consensus')) or 'Not available'),
        ('AI estimate', prediction or 'Not available'),
        ('Calendar actual', actual or 'Pending'),
    ]
    if research_actual:
        fields.append(('AI-reported actual', f'{research_actual} (verify source)'))
    fields.extend([('Prediction outcome', outcome or 'Not assessed'),
                   ('Gold direction', text(saved.get('goldDirection')) or 'Not assessed')])
    if actual and event.get('actualFetchedAt'):
        fields.append(('Actual received', displayed_time(event['actualFetchedAt'])))
    if safe_url(event.get('actualSourceUrl') or event.get('sourceUrl')):
        sources.insert(0, dict(kind='Calendar source', id=None, title='Calendar release data',
                              url=event.get('actualSourceUrl') or event['sourceUrl']))
    warning = text(saved.get('evidenceWarning')) or (
        ('Verified crawled primary sources support the cited passages. Other claims remain unverified.' if crawl_used
         else 'Search-grounded references support the cited passages. Other claims remain unverified.') if grounded else
        'Source support is unavailable. This saved report contains unverified AI analysis.')
    return dict(event=event, title=text(event.get('title')) or 'Economic event analysis',
                fields=fields, blocks=blocks, sources=sources, warning=warning,
                outcomeTone=outcome_tone(outcome), exportedAt=datetime.now(timezone.utc))


def _chunks(value, width=110, max_lines=18):
    """Keep Excel rows below its height limit without dropping long report text."""
    lines = []
    for line in text(value).split('\n'):
        lines.extend(textwrap.wrap(line, width=width, replace_whitespace=False, drop_whitespace=False) or [''])
    return ['\n'.join(lines[i:i + max_lines]) for i in range(0, len(lines), max_lines)] or ['']


def workbook_bytes(data):
    # This is the application's existing, portable workbook dependency.
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Analysis'
    sheet.sheet_view.showGridLines = False
    widths = [22, 18, 18, 18, 18, 16]
    for column, width in zip('ABCDEF', widths):
        sheet.column_dimensions[column].width = width
    row = 1
    C = EXPORT_COLORS
    navy, blue, muted = C['navy'], C['blue'], C['muted']
    tone = {'correct': C['correct'], 'incorrect': C['incorrect'], 'unclear': muted}[data['outcomeTone']]

    def cell(at, value, *, bold=False, color=C['body'], size=11):
        item = sheet[at]
        item.value = text(value)
        item.data_type = 's'  # External prose beginning with '=' must remain text.
        item.font = Font(name='Calibri', size=size, bold=bold, color=color)
        item.alignment = Alignment(vertical='top', wrap_text=True)
        return item

    def full(value, *, fill=None, bold=False, color=C['body'], size=11, height=None):
        nonlocal row
        for chunk in _chunks(value, width=max(40, math.floor(110 * 11 / size))):
            sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
            item = cell(f'A{row}', chunk, bold=bold, color=color, size=size)
            if fill:
                item.fill = PatternFill('solid', fgColor=fill)
            sheet.row_dimensions[row].height = max(height or 0, 23, (chunk.count('\n') + 1) * (size + 4) + 9)
            row += 1

    def heading(value):
        nonlocal row
        row += 1
        full(value, fill=C['heading_fill'], bold=True, color=navy, size=12, height=28)

    full('MACRO TERMINAL  /  ECONOMIC EVENT ANALYSIS', fill=navy, bold=True, color=C['white'], size=12, height=30)
    full(data['title'], bold=True, color=navy, size=18, height=40)
    full('Exported ' + displayed_time(data['exportedAt'].isoformat()), color=muted, size=10, height=24)
    heading('Release and forecast')
    for label, value in data['fields']:
        for index, chunk in enumerate(_chunks(value, width=72)):
            sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
            sheet.merge_cells(start_row=row, start_column=3, end_row=row, end_column=6)
            cell(f'A{row}', label if index == 0 else '', bold=True, color=muted, size=10)
            cell(f'C{row}', chunk, color=tone if label == 'Prediction outcome' else C['body'], bold=label == 'Prediction outcome')
            sheet.row_dimensions[row].height = max(25, (chunk.count('\n') + 1) * 15 + 9)
            row += 1
    heading('Evidence status')
    full(data['warning'], color=muted, size=10)
    for block in data['blocks']:
        if block['kind'] == 'heading':
            heading(block['text'])
        else:
            references = ' ' + ' '.join(f'[{number}]' for number in block['citations']) if block['citations'] else ''
            full(block['text'] + references)
    if data['sources']:
        heading('Sources')
        for source in data['sources']:
            ref = f" [{source['id']}]" if source['id'] is not None and source['kind'] == 'Search-grounded reference' else ''
            full(f"{source['kind']}{ref}: {source['title']}", bold=True, size=10)
            for chunk in _chunks(source['url']):
                link_row = row
                full(chunk, color=blue, size=10)
                sheet[f'A{link_row}'].hyperlink = source['url']
    sheet.freeze_panes = 'C5'
    sheet.print_options.horizontalCentered = True
    sheet.print_title_rows = '1:3'
    sheet.print_area = f'A1:F{row - 1}'
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = 'portrait'
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.oddFooter.center.text = 'Page &P of &N'
    sheet.oddFooter.right.text = 'Macro Terminal'
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def pdf_bytes(data):
    try:
        import reportlab
    except ImportError:
        # Optional project-local installation avoids modifying system Python.
        sys.path.insert(0, str(ROOT / '.local' / 'export-python'))
        try:
            import reportlab
        except ImportError:
            raise ValueError('PDF export needs reportlab. Install the project requirements with python3 -m pip install -r requirements.txt.') from None
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    with FONT_LOCK:
        if 'QuantraSans' not in pdfmetrics.getRegisteredFontNames():
            font_dir = Path(reportlab.__file__).parent / 'fonts'
            for name, filename in [('QuantraSans', 'Vera.ttf'), ('QuantraSansBold', 'VeraBd.ttf'),
                                   ('QuantraSansItalic', 'VeraIt.ttf'), ('QuantraSansBoldItalic', 'VeraBI.ttf')]:
                pdfmetrics.registerFont(TTFont(name, str(font_dir / filename)))
            pdfmetrics.registerFontFamily('QuantraSans', normal='QuantraSans', bold='QuantraSansBold',
                                          italic='QuantraSansItalic', boldItalic='QuantraSansBoldItalic')
    C = EXPORT_COLORS
    hexc = lambda k: colors.HexColor('#' + C[k])
    navy, muted = hexc('navy'), hexc('muted')
    tone = hexc({'correct': 'correct', 'incorrect': 'incorrect', 'unclear': 'muted'}[data['outcomeTone']])
    styles = {
        'brand': ParagraphStyle('brand', fontName='QuantraSansBold', fontSize=9, textColor=muted, spaceAfter=10),
        'title': ParagraphStyle('title', fontName='QuantraSansBold', fontSize=21, leading=27, textColor=navy, spaceAfter=9),
        'small': ParagraphStyle('small', fontName='QuantraSans', fontSize=8.5, leading=12, textColor=muted, spaceAfter=8),
        'heading': ParagraphStyle('heading', fontName='QuantraSansBold', fontSize=12, leading=17, textColor=navy, spaceBefore=15, spaceAfter=7, keepWithNext=True),
        'body': ParagraphStyle('body', fontName='QuantraSans', fontSize=10, leading=15, textColor=hexc('body'), spaceAfter=9, splitLongWords=True),
        'label': ParagraphStyle('label', fontName='QuantraSansBold', fontSize=8.5, leading=13, textColor=muted),
        'value': ParagraphStyle('value', fontName='QuantraSans', fontSize=9, leading=13, textColor=hexc('body')),
        'outcome': ParagraphStyle('outcome', fontName='QuantraSansBold', fontSize=9, leading=13, textColor=tone),
    }

    def paragraph(value, style='body'):
        # Only generated, escaped markup is sent to ReportLab's paragraph parser.
        value = text(value).replace('\u2011', '-').replace('\u2013', '-').replace('\u2014', '-')
        return Paragraph(xml_escape(value).replace('\n', '<br/>'), styles[style])

    stream = BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=A4, leftMargin=43, rightMargin=43,
                            topMargin=42, bottomMargin=43, title=data['title'], author='Macro Terminal')
    story = [paragraph('MACRO TERMINAL  /  ECONOMIC EVENT ANALYSIS', 'brand'), paragraph(data['title'], 'title'),
             paragraph('Exported ' + displayed_time(data['exportedAt'].isoformat()), 'small')]
    metrics = []
    for label, value in data['fields']:
        for index, chunk in enumerate(_chunks(value, width=62, max_lines=14)):
            metrics.append([paragraph(label if index == 0 else '', 'label'),
                            paragraph(chunk, 'outcome' if label == 'Prediction outcome' else 'value')])
    table = Table(metrics, colWidths=[124, A4[0] - 210], hAlign='LEFT')
    table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'),
                               ('BACKGROUND', (0, 0), (0, -1), hexc('label_fill')),
                               ('LINEBELOW', (0, 0), (-1, -1), 0.4, hexc('rule')),
                               ('LEFTPADDING', (0, 0), (-1, -1), 9), ('RIGHTPADDING', (0, 0), (-1, -1), 9),
                               ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
    story.extend([table, Spacer(1, 12), paragraph(data['warning'], 'small')])
    for block in data['blocks']:
        refs = ' ' + ' '.join(f'[{number}]' for number in block['citations']) if block['citations'] else ''
        story.append(paragraph(block['text'] + refs, 'heading' if block['kind'] == 'heading' else 'body'))
    if data['sources']:
        story.append(paragraph('Sources', 'heading'))
        for source in data['sources']:
            ref = f" [{source['id']}]" if source['id'] is not None and source['kind'] == 'Search-grounded reference' else ''
            story.append(paragraph(f"{source['kind']}{ref}: {source['title']}", 'small'))
            href = xml_escape(source['url'], {'"': '&quot;'})
            story.append(Paragraph(f'<link href="{href}" color="#315FBD">{xml_escape(source["url"])}</link>', styles['small']))

    def footer(canvas, document):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor('#' + EXPORT_COLORS['footer_rule']))
        canvas.line(43, 31, A4[0] - 43, 31)
        canvas.setFont('QuantraSans', 8)
        canvas.setFillColor(muted)
        canvas.drawString(43, 19, 'Macro Terminal economic event analysis')
        canvas.drawRightString(A4[0] - 43, 19, f'Page {document.page}')
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return stream.getvalue()


def export_analysis(event_id, format):
    if not isinstance(format, str) or format not in MIME:
        raise ValueError('Choose Excel (.xlsx) or PDF (.pdf) for the analysis export.')
    data = snapshot(event_id)
    title = re.sub(r'[^a-zA-Z0-9]+', '-', data['title']).strip('-').lower()[:70] or 'economic-event'
    day = text(data['event'].get('date'))[:10]
    day = day if re.fullmatch(r'\d{4}-\d{2}-\d{2}', day) else 'undated'
    content = workbook_bytes(data) if format == 'xlsx' else pdf_bytes(data)
    return dict(filename=f'{title}-{day}-analysis.{format}', mime=MIME[format], data=content)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--event', required=True)
    parser.add_argument('--format', required=True, choices=MIME)
    args = parser.parse_args()
    try:
        result = export_analysis(args.event, args.format)
        result['content'] = base64.b64encode(result.pop('data')).decode('ascii')
        print(json.dumps(result))
    except ValueError as error:
        print(json.dumps({'error': str(error)}))
    except Exception:
        print(json.dumps({'error': 'The saved analysis could not be exported. Please try again.'}))


if __name__ == '__main__':
    main()
