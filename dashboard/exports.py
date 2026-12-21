import csv
import io
from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from voting.services import compute_results_payload


def _outcome_text(payload: dict) -> str:
    if payload['kpis']['votes_cast'] == 0:
        return 'Wali cod lama dhiiban'
    if payload['is_tie']:
        return f"Isle'eg: {', '.join(payload['leaders'])}"
    if payload['election']['effective_status'] == 'CLOSED':
        return f"Guuleyste: {payload['leaders'][0]}"
    return f"Hoggaamiye (Hadda): {payload['leaders'][0]}"


def export_results_csv(payload: dict | None = None) -> HttpResponse:
    payload = payload or compute_results_payload()
    output = io.StringIO()
    output.write('\ufeff')  # UTF-8 BOM for Excel
    writer = csv.writer(output)

    writer.writerow(['Doorashada', payload['election']['name']])
    writer.writerow(['Xaaladda', payload['election']['status_label']])
    writer.writerow(['Waqtiga Warbixinta', timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')])
    writer.writerow(['Natiijada Guud', _outcome_text(payload)])
    writer.writerow([])

    writer.writerow(['Codeeyayaal Diiwaangashan', 'Codad La Dhiibtay', 'Turnout %', 'Aan Wali Codayn'])
    kpis = payload['kpis']
    writer.writerow([kpis['total_voters'], kpis['votes_cast'], f"{kpis['turnout_pct']}%", kpis['remaining_voters']])
    writer.writerow([])

    writer.writerow(['Kala Sarayn', 'Musharax', 'Xisbi', 'Codad', 'Boqolkiiba %', 'Calaamad'])
    for idx, c in enumerate(payload['candidates'], start=1):
        badge = "Isle'eg / Hoggaamiye" if (c['is_leader'] and payload['is_tie']) else ('Hoggaamiye' if c['is_leader'] else '')
        writer.writerow([idx, c['full_name'], c['party'], c['votes'], f"{c['percentage']}%", badge])
    writer.writerow([])

    writer.writerow(['Goobta', 'Gobolka', 'Xaalad', 'Diiwaangashan', 'Codad', 'Turnout %'])
    for loc in payload['locations']:
        writer.writerow([loc['name'], loc['region'], loc['status'], loc['registered_voters'], loc['votes'], f"{loc['turnout_pct']}%"])

    resp = HttpResponse(output.getvalue(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = 'attachment; filename="warbixinta_doorashada.csv"'
    return resp


def export_results_xlsx(payload: dict | None = None) -> HttpResponse:
    payload = payload or compute_results_payload()
    wb = Workbook()
    header_fill = PatternFill(start_color='0B2545', end_color='0B2545', fill_type='solid')
    header_font = Font(color='FFFFFF', bold=True)
    bold_font = Font(bold=True)

    # Sheet 1: Summary & Candidates
    ws1 = wb.active
    ws1.title = 'Natiijada & Musharaxiinta'
    ws1.append(['Magaca Doorashada', payload['election']['name']])
    ws1.append(['Xaaladda', payload['election']['status_label']])
    ws1.append(['Waqtiga Warbixinta', timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')])
    ws1.append(['Natiijada Guud', _outcome_text(payload)])
    ws1.append([])

    kpis = payload['kpis']
    ws1.append(['Codeeyayaal Diiwaangashan', 'Codad La Dhiibtay', 'Turnout %', 'Aan Wali Codayn'])
    for cell in ws1[ws1.max_row]:
        cell.font = bold_font
    ws1.append([kpis['total_voters'], kpis['votes_cast'], kpis['turnout_pct'], kpis['remaining_voters']])
    ws1.append([])

    ws1.append(['Kala Sarayn', 'Musharax', 'Xisbi', 'Codad', 'Boqolkiiba %', 'Calaamad'])
    for cell in ws1[ws1.max_row]:
        cell.fill = header_fill
        cell.font = header_font

    for idx, c in enumerate(payload['candidates'], start=1):
        badge = "Isle'eg / Hoggaamiye" if (c['is_leader'] and payload['is_tie']) else ('Hoggaamiye' if c['is_leader'] else '')
        ws1.append([idx, c['full_name'], c['party'], c['votes'], c['percentage'], badge])

    # Sheet 2: Locations
    ws2 = wb.create_sheet('Goobaha')
    ws2.append(['Goobta', 'Gobolka', 'Xaalad', 'Diiwaangashan', 'Codad', 'Turnout %'])
    for cell in ws2[1]:
        cell.fill = header_fill
        cell.font = header_font
    for loc in payload['locations']:
        ws2.append([loc['name'], loc['region'], loc['status'], loc['registered_voters'], loc['votes'], loc['turnout_pct']])

    # Sheet 3: Timeline
    ws3 = wb.create_sheet('Codadka Waqtiga')
    ws3.append(['Waqtiga', 'Codad Cusub', 'Wadarta Guud'])
    for cell in ws3[1]:
        cell.fill = header_fill
        cell.font = header_font
    for t in payload['timeline']:
        ws3.append([t['time'], t['votes'], t['cumulative']])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    resp = HttpResponse(
        buf.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    resp['Content-Disposition'] = 'attachment; filename="warbixinta_doorashada.xlsx"'
    return resp


def export_results_pdf(payload: dict | None = None) -> HttpResponse:
    payload = payload or compute_results_payload()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=payload['election']['name'])
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph(f"<b>{payload['election']['name']} - Warbixinta Natiijada</b>", styles['Title']))
    elements.append(Spacer(1, 8))
    elements.append(
        Paragraph(
            f"Xaaladda: <b>{payload['election']['status_label']}</b> | "
            f"Waqtiga: {timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')}",
            styles['Normal'],
        )
    )
    elements.append(Spacer(1, 6))
    elements.append(Paragraph(f"<b>Natiijada Guud:</b> {_outcome_text(payload)}", styles['Heading3']))
    elements.append(Spacer(1, 10))

    kpis = payload['kpis']
    kpi_table = Table(
        [
            ['Diiwaangashan', 'Codad La Dhiibtay', 'Turnout %', 'Aan Wali Codayn'],
            [str(kpis['total_voters']), str(kpis['votes_cast']), f"{kpis['turnout_pct']}%", str(kpis['remaining_voters'])],
        ],
        colWidths=[125, 125, 110, 125],
    )
    kpi_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0B2545')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(kpi_table)
    elements.append(Spacer(1, 16))

    elements.append(Paragraph('<b>Natiijada Musharaxiinta</b>', styles['Heading2']))
    cand_rows = [['#', 'Musharax', 'Xisbi', 'Codad', '%', 'Xaalad']]
    for idx, c in enumerate(payload['candidates'], start=1):
        badge = "Isle'eg" if (c['is_leader'] and payload['is_tie']) else ('Hoggaamiye' if c['is_leader'] else '-')
        cand_rows.append([str(idx), c['full_name'], c['party'], str(c['votes']), f"{c['percentage']}%", badge])
    cand_table = Table(cand_rows, colWidths=[30, 165, 125, 55, 55, 75])
    cand_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1D4ED8')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.lightgrey),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('ALIGN', (3, 0), (4, -1), 'RIGHT'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(cand_table)
    elements.append(Spacer(1, 16))

    elements.append(Paragraph('<b>Natiijada Goobaha</b>', styles['Heading2']))
    loc_rows = [['Goobta', 'Gobolka', 'Xaalad', 'Diiwaangashan', 'Codad', 'Turnout']]
    for loc in payload['locations']:
        loc_rows.append([
            loc['name'],
            loc['region'],
            loc['status'],
            str(loc['registered_voters']),
            str(loc['votes']),
            f"{loc['turnout_pct']}%",
        ])
    loc_table = Table(loc_rows, colWidths=[110, 100, 75, 85, 65, 70])
    loc_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0B2545')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.lightgrey),
        ('ALIGN', (3, 0), (5, -1), 'RIGHT'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(loc_table)

    doc.build(elements)
    buf.seek(0)
    resp = HttpResponse(buf.read(), content_type='application/pdf')
    resp['Content-Disposition'] = 'attachment; filename="warbixinta_doorashada.pdf"'
    return resp
