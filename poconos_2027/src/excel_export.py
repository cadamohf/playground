"""Excel (.xlsx) deposit ledger and dynamic house/excursion budget exporter."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

if TYPE_CHECKING:
    from .ledger import TripLedgerManager


HEADER_FILL = PatternFill("solid", fgColor="1A73E8")
SUBHEADER_FILL = PatternFill("solid", fgColor="E8F0FE")
TOTAL_FILL = PatternFill("solid", fgColor="F1F3F4")
PAID_FILL = PatternFill("solid", fgColor="E6F4EA")
WARN_FILL = PatternFill("solid", fgColor="FEF7E0")
MUTED_FILL = PatternFill("solid", fgColor="F8F9FA")

HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
TITLE_FONT = Font(name="Calibri", size=15, bold=True, color="1A73E8")
SUBTITLE_FONT = Font(name="Calibri", size=10, italic=True, color="5F6368")
BOLD_FONT = Font(name="Calibri", size=11, bold=True, color="202124")
BODY_FONT = Font(name="Calibri", size=11, color="202124")
GREEN_BOLD_FONT = Font(name="Calibri", size=11, bold=True, color="137333")
AMBER_BOLD_FONT = Font(name="Calibri", size=11, bold=True, color="B06000")

THIN_BORDER = Border(
    left=Side(style="thin", color="DADCE0"),
    right=Side(style="thin", color="DADCE0"),
    top=Side(style="thin", color="DADCE0"),
    bottom=Side(style="thin", color="DADCE0"),
)

CURRENCY_FMT = "$#,##0.00"
PERCENT_FMT = "0.0%"


def _style_header_row(ws, row_idx: int, col_count: int) -> None:
    ws.row_dimensions[row_idx].height = 24
    for col in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER


def _autofit_columns(ws, min_width: int = 12, max_width: int = 44) -> None:
    for col_cells in ws.columns:
        col_letter = get_column_letter(col_cells[0].column)
        best = min_width
        for cell in col_cells:
            val = cell.value
            if val is None:
                continue
            text = str(val)
            # Ignore formulas when measuring width
            if text.startswith("="):
                best = max(best, 14)
            else:
                longest_line = max((len(line) for line in text.splitlines()), default=0)
                best = max(best, min(max_width, longest_line + 4))
        ws.column_dimensions[col_letter].width = best


def export_ledger_workbook(mgr: TripLedgerManager, output_path: Path) -> Path:
    """Generate a formatted 4-tab Excel (.xlsx) ledger workbook."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    group = mgr.group_summary()
    breakdown = group["cost_breakdown"]
    deposits = group["deposit_log"]

    wb = Workbook()

    # ------------------------------------------------------------------
    # Tab 1: Summary & Balances
    # ------------------------------------------------------------------
    ws1 = wb.active
    ws1.title = "Summary & Balances"
    ws1.views.sheetView[0].showGridLines = True

    ws1["A1"] = group["trip_title"]
    ws1["A1"].font = TITLE_FONT
    ws1["A2"] = (
        f"Dates: {group['dates']['check_in']} to {group['dates']['check_out']} "
        f"({group['dates']['nights']} nights) | "
        f"House Status: {'Confirmed — ' + str(group['selected_house_name']) if group['house_selected'] else 'TBD (Placeholder Estimate)'} | "
        f"Updated: {mgr.ledger['last_updated_utc']}"
    )
    ws1["A2"].font = SUBTITLE_FONT

    headers1 = [
        "Family",
        "Guests",
        "Emails",
        "Est. Total Share",
        "Paid So Far",
        "Remaining Balance",
        "% Paid",
        "Next Due",
    ]
    start_row = 4
    for col, h in enumerate(headers1, start=1):
        ws1.cell(row=start_row, column=col, value=h)
    _style_header_row(ws1, start_row, len(headers1))

    r = start_row + 1
    first_fam_row = r
    for fam in group["families"]:
        next_due = next((i for i in fam["installments"] if i["outstanding"] > 0), None)
        next_str = f"{next_due['due_date']} (${next_due['outstanding']:,.2f})" if next_due else "Paid in Full"

        ws1.cell(row=r, column=1, value=fam["name"]).font = BOLD_FONT
        c_size = ws1.cell(row=r, column=2, value=fam["size"])
        c_size.alignment = Alignment(horizontal="center")
        c_size.font = BODY_FONT
        ws1.cell(row=r, column=3, value=", ".join(fam["emails"])).font = BODY_FONT

        c_share = ws1.cell(row=r, column=4, value=fam["total_share"])
        c_share.number_format = CURRENCY_FMT
        c_share.font = BODY_FONT

        # Dynamic SUMIF from Who Paid tab so adding rows there updates totals automatically!
        c_paid = ws1.cell(row=r, column=5, value=f'=SUMIF(\'Who Paid (Deposit Log)\'!B:B, A{r}, \'Who Paid (Deposit Log)\'!C:C)')
        c_paid.number_format = CURRENCY_FMT
        c_paid.font = GREEN_BOLD_FONT
        c_paid.fill = PAID_FILL

        c_rem = ws1.cell(row=r, column=6, value=f"=MAX(0, D{r}-E{r})")
        c_rem.number_format = CURRENCY_FMT
        c_rem.font = BODY_FONT

        c_pct = ws1.cell(row=r, column=7, value=f"=IF(D{r}=0, 1, E{r}/D{r})")
        c_pct.number_format = PERCENT_FMT
        c_pct.font = BODY_FONT
        c_pct.alignment = Alignment(horizontal="right")

        ws1.cell(row=r, column=8, value=next_str).font = BODY_FONT

        for col in range(1, len(headers1) + 1):
            ws1.cell(row=r, column=col).border = THIN_BORDER
        r += 1

    last_fam_row = r - 1
    ws1.cell(row=r, column=1, value="GROUP TOTAL").font = BOLD_FONT
    c_tot_guests = ws1.cell(row=r, column=2, value=f"=SUM(B{first_fam_row}:B{last_fam_row})")
    c_tot_guests.alignment = Alignment(horizontal="center")
    c_tot_guests.font = BOLD_FONT
    ws1.cell(row=r, column=3, value=f"{len(group['families'])} Families").font = BOLD_FONT

    for col_idx, col_letter in ((4, "D"), (5, "E"), (6, "F")):
        c = ws1.cell(row=r, column=col_idx, value=f"=SUM({col_letter}{first_fam_row}:{col_letter}{last_fam_row})")
        c.number_format = CURRENCY_FMT
        c.font = GREEN_BOLD_FONT if col_idx == 5 else BOLD_FONT

    c_tot_pct = ws1.cell(row=r, column=7, value=f"=IF(D{r}=0, 1, E{r}/D{r})")
    c_tot_pct.number_format = PERCENT_FMT
    c_tot_pct.font = BOLD_FONT
    ws1.cell(row=r, column=8, value="All paid before Dec 2027").font = SUBTITLE_FONT

    for col in range(1, len(headers1) + 1):
        cell = ws1.cell(row=r, column=col)
        cell.fill = TOTAL_FILL
        cell.border = THIN_BORDER

    ws1.freeze_panes = "A5"
    _autofit_columns(ws1)

    # ------------------------------------------------------------------
    # Tab 2: Who Paid (Deposit Log)
    # ------------------------------------------------------------------
    ws2 = wb.create_sheet(title="Who Paid (Deposit Log)")
    ws2["A1"] = "Who Paid So Far — Verified Deposit Ledger"
    ws2["A1"].font = TITLE_FONT
    ws2["A2"] = "Log every family deposit here (Zelle, Venmo, Cash, etc.). Tab 1 automatically sums each family's payments."
    ws2["A2"].font = SUBTITLE_FONT

    headers2 = ["Date", "Family", "Amount", "Method", "Status", "Note", "Deposit ID"]
    for col, h in enumerate(headers2, start=1):
        ws2.cell(row=4, column=col, value=h)
    _style_header_row(ws2, 4, len(headers2))

    row2 = 5
    first_dep_row = row2
    for dep in deposits:
        ws2.cell(row=row2, column=1, value=dep["date"]).font = BODY_FONT
        ws2.cell(row=row2, column=2, value=dep["family_name"]).font = BOLD_FONT
        c_amt = ws2.cell(row=row2, column=3, value=dep["amount"])
        c_amt.number_format = CURRENCY_FMT
        c_amt.font = GREEN_BOLD_FONT
        c_amt.fill = PAID_FILL
        ws2.cell(row=row2, column=4, value=dep["method"]).font = BODY_FONT
        c_st = ws2.cell(row=row2, column=5, value="VERIFIED" if dep["verified"] else "PENDING")
        c_st.alignment = Alignment(horizontal="center")
        c_st.font = GREEN_BOLD_FONT if dep["verified"] else AMBER_BOLD_FONT
        ws2.cell(row=row2, column=6, value=dep["note"]).font = BODY_FONT
        ws2.cell(row=row2, column=7, value=dep["deposit_id"]).font = SUBTITLE_FONT
        for col in range(1, len(headers2) + 1):
            ws2.cell(row=row2, column=col).border = THIN_BORDER
        row2 += 1

    last_dep_row = max(first_dep_row, row2 - 1)
    ws2.cell(row=row2, column=1, value="TOTAL COLLECTED").font = BOLD_FONT
    ws2.cell(row=row2, column=2, value=f"{len(deposits)} payments").font = BOLD_FONT
    c_dep_tot = ws2.cell(row=row2, column=3, value=f"=SUM(C{first_dep_row}:C{last_dep_row})" if deposits else 0.0)
    c_dep_tot.number_format = CURRENCY_FMT
    c_dep_tot.font = GREEN_BOLD_FONT
    for col in range(1, len(headers2) + 1):
        cell = ws2.cell(row=row2, column=col)
        cell.fill = TOTAL_FILL
        cell.border = THIN_BORDER

    ws2.freeze_panes = "A5"
    _autofit_columns(ws2)

    # ------------------------------------------------------------------
    # Tab 3: House & Excursions
    # ------------------------------------------------------------------
    ws3 = wb.create_sheet(title="House & Excursions")
    ws3["A1"] = "House & Excursion Ticket Cost Breakdown"
    ws3["A1"].font = TITLE_FONT
    ws3["A2"] = "Items marked INCLUDED or TBD ESTIMATE count toward current shares. OPTIONAL / PENDING items add automatically once approved."
    ws3["A2"].font = SUBTITLE_FONT

    headers3 = [
        "Item",
        "Category",
        "Status",
        "Split Rule",
        "Dambroise (6)",
        "Adamoh-Faniyan (4)",
        "Gilbert / Colon (4)",
        "Group Total",
        "Notes",
    ]
    for col, h in enumerate(headers3, start=1):
        ws3.cell(row=4, column=col, value=h)
    _style_header_row(ws3, 4, len(headers3))

    row3 = 5
    for item in breakdown["items"]:
        st = item["status"]
        label = (
            "INCLUDED" if st in ("confirmed", "approved")
            else ("TBD ESTIMATE" if st == "tbd_estimate" else "OPTIONAL / PENDING")
        )
        ws3.cell(row=row3, column=1, value=item["name"]).font = BOLD_FONT
        ws3.cell(row=row3, column=2, value=item["category"]).font = BODY_FONT
        c_st = ws3.cell(row=row3, column=3, value=label)
        c_st.alignment = Alignment(horizontal="center")
        if label == "INCLUDED":
            c_st.fill = PAID_FILL
            c_st.font = GREEN_BOLD_FONT
        elif label == "TBD ESTIMATE":
            c_st.fill = WARN_FILL
            c_st.font = AMBER_BOLD_FONT
        else:
            c_st.fill = MUTED_FILL
            c_st.font = SUBTITLE_FONT

        ws3.cell(row=row3, column=4, value=item["split_method"]).font = BODY_FONT

        shares = item["family_shares"]
        for idx, fid in enumerate(("dambroise", "adamoh_faniyan", "gilbert_colon"), start=5):
            c = ws3.cell(row=row3, column=idx, value=shares.get(fid, 0.0))
            c.number_format = CURRENCY_FMT
            c.font = BODY_FONT if item["included_in_totals"] else SUBTITLE_FONT

        c_tot = ws3.cell(row=row3, column=8, value=f"=SUM(E{row3}:G{row3})")
        c_tot.number_format = CURRENCY_FMT
        c_tot.font = BOLD_FONT if item["included_in_totals"] else SUBTITLE_FONT

        ws3.cell(row=row3, column=9, value=item.get("notes", "")).font = SUBTITLE_FONT
        for col in range(1, len(headers3) + 1):
            ws3.cell(row=row3, column=col).border = THIN_BORDER
        row3 += 1

    # Active total row (SUMIFS for INCLUDED + TBD ESTIMATE)
    last_item_row = max(5, row3 - 1)
    ws3.cell(row=row3, column=1, value="ACTIVE BUDGET TOTAL (Included + TBD Estimate)").font = BOLD_FONT
    for col_idx, col_letter in ((5, "E"), (6, "F"), (7, "G"), (8, "H")):
        formula = (
            f'=SUMIF(C5:C{last_item_row},"INCLUDED",{col_letter}5:{col_letter}{last_item_row})'
            f'+SUMIF(C5:C{last_item_row},"TBD ESTIMATE",{col_letter}5:{col_letter}{last_item_row})'
        )
        c = ws3.cell(row=row3, column=col_idx, value=formula)
        c.number_format = CURRENCY_FMT
        c.font = BOLD_FONT
    for col in range(1, len(headers3) + 1):
        cell = ws3.cell(row=row3, column=col)
        cell.fill = TOTAL_FILL
        cell.border = THIN_BORDER

    ws3.freeze_panes = "A5"
    _autofit_columns(ws3)

    # ------------------------------------------------------------------
    # Tab 4: Quarterly Schedule
    # ------------------------------------------------------------------
    ws4 = wb.create_sheet(title="Quarterly Schedule")
    ws4["A1"] = "Quarterly Payment Schedule (All Paid Before December 2027)"
    ws4["A1"].font = TITLE_FONT
    ws4["A2"] = "Milestones: March 1, June 1, September 1, and November 1, 2027 (after $150 starter deposit per family)."
    ws4["A2"].font = SUBTITLE_FONT

    headers4 = ["Family", "Milestone", "Due Date", "Scheduled", "Paid", "Outstanding", "Status"]
    for col, h in enumerate(headers4, start=1):
        ws4.cell(row=4, column=col, value=h)
    _style_header_row(ws4, 4, len(headers4))

    row4 = 5
    for fam in group["families"]:
        for inst in fam["installments"]:
            ws4.cell(row=row4, column=1, value=fam["name"]).font = BOLD_FONT
            ws4.cell(row=row4, column=2, value=inst["label"]).font = BODY_FONT
            ws4.cell(row=row4, column=3, value=inst["due_date"]).font = BODY_FONT
            c_sched = ws4.cell(row=row4, column=4, value=inst["amount"])
            c_sched.number_format = CURRENCY_FMT
            c_sched.font = BODY_FONT
            c_paid = ws4.cell(row=row4, column=5, value=inst["paid"])
            c_paid.number_format = CURRENCY_FMT
            c_paid.font = GREEN_BOLD_FONT if inst["paid"] > 0 else BODY_FONT
            c_out = ws4.cell(row=row4, column=6, value=f"=MAX(0, D{row4}-E{row4})")
            c_out.number_format = CURRENCY_FMT
            c_out.font = BODY_FONT
            c_st = ws4.cell(row=row4, column=7, value=inst["status"].upper())
            c_st.alignment = Alignment(horizontal="center")
            if inst["status"] == "paid":
                c_st.fill = PAID_FILL
                c_st.font = GREEN_BOLD_FONT
            elif inst["status"] == "partial":
                c_st.fill = WARN_FILL
                c_st.font = AMBER_BOLD_FONT
            else:
                c_st.font = BODY_FONT
            for col in range(1, len(headers4) + 1):
                ws4.cell(row=row4, column=col).border = THIN_BORDER
            row4 += 1

    last_sched_row = row4 - 1
    ws4.cell(row=row4, column=1, value="TOTAL INSTALLMENTS").font = BOLD_FONT
    for col_idx, col_letter in ((4, "D"), (5, "E"), (6, "F")):
        c = ws4.cell(row=row4, column=col_idx, value=f"=SUM({col_letter}5:{col_letter}{last_sched_row})")
        c.number_format = CURRENCY_FMT
        c.font = BOLD_FONT
    for col in range(1, len(headers4) + 1):
        cell = ws4.cell(row=row4, column=col)
        cell.fill = TOTAL_FILL
        cell.border = THIN_BORDER

    ws4.freeze_panes = "A5"
    _autofit_columns(ws4)

    # ------------------------------------------------------------------
    # Tab 5: Daily Trip Schedule (Live Embed for Google Site!)
    # ------------------------------------------------------------------
    ws5 = wb.create_sheet(title="Daily Trip Schedule")
    ws5["A1"] = "2027 Poconos Winter Trip — Live Daily Schedule"
    ws5["A1"].font = TITLE_FONT
    house_text = (
        f"Confirmed House: {group['selected_house_name']}"
        if group["house_selected"]
        else "House: TBD (Mount Pocono / Long Pond / Tannersville Corridor)"
    )
    ws5["A2"] = (
        f"Dec 16 – Dec 21, 2027 (5 Nights, Thu–Tue) | {house_text} | "
        f"Updated: {mgr.ledger['last_updated_utc']}"
    )
    ws5["A2"].font = SUBTITLE_FONT

    headers5 = ["Day", "Date", "Time", "Activity", "Location / Venue", "Status", "Estimated Cost", "Notes"]
    for col, h in enumerate(headers5, start=1):
        ws5.cell(row=4, column=col, value=h)
    _style_header_row(ws5, 4, len(headers5))

    row5 = 5
    for act in mgr.plan.get("activities", []):
        st = str(act.get("status", "planned")).upper()
        ws5.cell(row=row5, column=1, value=act.get("day_label", "")).font = BOLD_FONT
        ws5.cell(row=row5, column=2, value=act.get("date", "")).font = BODY_FONT
        ws5.cell(row=row5, column=3, value=act.get("time_slot", "TBD")).font = BODY_FONT
        ws5.cell(row=row5, column=4, value=act.get("title", "")).font = BOLD_FONT
        ws5.cell(row=row5, column=5, value=act.get("location", "TBD")).font = BODY_FONT

        c_st = ws5.cell(row=row5, column=6, value=st)
        c_st.alignment = Alignment(horizontal="center")
        if st == "CONFIRMED":
            c_st.fill = PAID_FILL
            c_st.font = GREEN_BOLD_FONT
        elif st == "PLANNED":
            c_st.fill = SUBHEADER_FILL
            c_st.font = BOLD_FONT
        else:
            c_st.fill = WARN_FILL
            c_st.font = AMBER_BOLD_FONT

        ws5.cell(row=row5, column=7, value=act.get("estimated_cost", "TBD")).font = BODY_FONT
        c_notes = ws5.cell(row=row5, column=8, value=act.get("notes", ""))
        c_notes.font = SUBTITLE_FONT
        c_notes.alignment = Alignment(wrap_text=True)

        for col in range(1, len(headers5) + 1):
            ws5.cell(row=row5, column=col).border = THIN_BORDER
        row5 += 1

    ws5.freeze_panes = "A5"
    _autofit_columns(ws5)

    wb.save(output_path)
    return output_path
