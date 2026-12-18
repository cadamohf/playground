"""Command-line interface for the 2027 Poconos Winter Trip Agent."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from dataclasses import asdict
from pathlib import Path

from .excel_export import export_ledger_workbook
from .ledger import TripLedgerManager

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"


def _parse_family_counts(raw: str | None) -> dict[str, int] | None:
    if not raw:
        return None
    counts: dict[str, int] = {}
    for pair in raw.split(","):
        if not pair.strip():
            continue
        fid, qty = pair.split("=", 1)
        counts[fid.strip()] = int(qty.strip())
    return counts


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="2027 Poconos Winter Trip Agent CLI")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Print JSON summary of group & family deposit balances")

    dep = sub.add_parser("record-deposit", help="Record a verified family deposit")
    dep.add_argument("--family", required=True, choices=["dambroise", "adamoh_faniyan", "gilbert_colon"])
    dep.add_argument("--amount", required=True, type=float)
    dep.add_argument("--date", default=None, help="YYYY-MM-DD (defaults to today)")
    dep.add_argument("--method", default="Zelle")
    dep.add_argument("--note", default="")
    dep.add_argument("--message-id", default=None)

    house = sub.add_parser("set-house", help="Set or update the chosen house/cabin cost and recalculate shares")
    house.add_argument("--name", required=True, help="House or cabin name")
    house.add_argument("--total-cost", required=True, type=float, help="Total 5-night cost including taxes/fees")
    house.add_argument(
        "--split-method",
        default="equal_per_family",
        choices=["equal_per_family", "per_person"],
    )
    house.add_argument("--status", default="confirmed", choices=["tbd_estimate", "confirmed"])
    house.add_argument("--url", default=None)
    house.add_argument("--notes", default=None)

    add_exc = sub.add_parser("add-excursion", help="Add an excursion ticket line item and recalculate shares")
    add_exc.add_argument("--name", required=True)
    add_exc.add_argument(
        "--split-method",
        default="per_person",
        choices=["per_person", "equal_per_family", "per_family_counts", "flat_per_family"],
    )
    add_exc.add_argument("--unit-cost", type=float, default=None, help="Ticket price per person or per unit")
    add_exc.add_argument("--total-cost", type=float, default=None, help="Flat total group cost")
    add_exc.add_argument(
        "--status",
        default="approved",
        choices=["approved", "pending_group_decision", "declined"],
    )
    add_exc.add_argument(
        "--families",
        default=None,
        help="Comma-separated family_ids (defaults to all 3 families)",
    )
    add_exc.add_argument(
        "--counts",
        default=None,
        help="Optional per-family ticket counts, e.g. dambroise=4,adamoh_faniyan=2,gilbert_colon=2",
    )
    add_exc.add_argument("--item-id", default=None)
    add_exc.add_argument("--notes", default="")

    upd_exc = sub.add_parser("set-excursion-status", help="Approve, decline, or reprice an existing excursion")
    upd_exc.add_argument("--item-id", required=True)
    upd_exc.add_argument("--status", required=True, choices=["approved", "pending_group_decision", "declined"])
    upd_exc.add_argument("--unit-cost", type=float, default=None)
    upd_exc.add_argument("--total-cost", type=float, default=None)
    upd_exc.add_argument("--families", default=None)
    upd_exc.add_argument("--counts", default=None)

    rem = sub.add_parser("check-reminders", help="Compute due payment reminders for a date")
    rem.add_argument("--date", default=None, help="YYYY-MM-DD (defaults to today)")
    rem.add_argument("--write-html-dir", type=Path, default=None, help="Optional dir to save HTML email files")

    grp_rem = sub.add_parser("render-group-reminder", help="Render group-wide Who Paid & pre-Q1 ledger email HTML")
    grp_rem.add_argument(
        "--headline",
        default="Who Paid So Far & Upcoming Q1 Deposit Reminder (Due March 1, 2027)",
    )
    grp_rem.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUTPUT_DIR / "Poconos_2027_Group_Ledger_Reminder.html",
    )

    sent = sub.add_parser("mark-reminder-sent", help="Record that a reminder key was sent or drafted")
    sent.add_argument("--key", required=True)
    sent.add_argument("--mode", default="sent", choices=["sent", "drafted"])
    sent.add_argument("--note", default="")

    prop = sub.add_parser("propose-change", help="Log a proposed activity change and render Gmail draft HTML")
    prop.add_argument("--proposed-by", required=True)
    prop.add_argument("--summary", required=True)
    prop.add_argument("--activity-id", default=None)
    prop.add_argument("--proposed-date", default=None)
    prop.add_argument("--cost-impact", default="TBD")
    prop.add_argument("--message-id", default=None)
    prop.add_argument("--write-html", type=Path, default=None)

    dash = sub.add_parser("render-dashboard", help="Render the live HTML trip dashboard")
    dash.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR / "Poconos_2027_Trip_Dashboard.html")

    xlsx = sub.add_parser("export-excel", help="Export formatted 5-tab Excel (.xlsx) ledger & daily schedule")
    xlsx.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR / "Poconos_2027_Deposit_Ledger.xlsx")

    act_up = sub.add_parser("upsert-activity", help="Add or update a daily trip schedule activity")
    act_up.add_argument("--id", required=True, dest="activity_id")
    act_up.add_argument("--date", required=True, help="YYYY-MM-DD")
    act_up.add_argument("--title", required=True)
    act_up.add_argument("--time-slot", default="TBD")
    act_up.add_argument("--category", default="group")
    act_up.add_argument("--status", default="planned", choices=["confirmed", "planned", "optional", "tbd"])
    act_up.add_argument("--location", default="TBD")
    act_up.add_argument("--estimated-cost", default="TBD")
    act_up.add_argument("--notes", default="")
    act_up.add_argument("--day-label", default=None)

    act_rm = sub.add_parser("remove-activity", help="Remove an activity from the daily trip schedule")
    act_rm.add_argument("--id", required=True, dest="activity_id")

    sheet_id = sub.add_parser("set-drive-sheet", help="Save the live Google Sheet file ID for Drive sync")
    sheet_id.add_argument("--file-id", required=True)
    sheet_id.add_argument("--url", default=None)

    ana = sub.add_parser("analyze-email", help="Use Gemini (gemini-4-hydrogen) to classify a participant email")
    ana.add_argument("--sender", required=True)
    ana.add_argument("--subject", required=True)
    ana.add_argument("--body", required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    mgr = TripLedgerManager(args.data_dir)

    if args.command == "status":
        print(json.dumps(mgr.group_summary(), indent=2))
        return 0

    if args.command == "record-deposit":
        result = mgr.record_deposit(
            family_id=args.family,
            amount=args.amount,
            date_str=args.date,
            method=args.method,
            note=args.note,
            source_message_id=args.message_id,
        )
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "set-house":
        result = mgr.set_house(
            name=args.name,
            total_cost=args.total_cost,
            split_method=args.split_method,
            status=args.status,
            url=args.url,
            notes=args.notes,
        )
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "add-excursion":
        families = [f.strip() for f in args.families.split(",") if f.strip()] if args.families else None
        result = mgr.add_excursion(
            name=args.name,
            split_method=args.split_method,
            unit_cost=args.unit_cost,
            total_cost=args.total_cost,
            status=args.status,
            participating_families=families,
            per_family_counts=_parse_family_counts(args.counts),
            item_id=args.item_id,
            notes=args.notes,
        )
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "set-excursion-status":
        families = [f.strip() for f in args.families.split(",") if f.strip()] if args.families else None
        result = mgr.set_excursion_status(
            item_id=args.item_id,
            status=args.status,
            unit_cost=args.unit_cost,
            total_cost=args.total_cost,
            participating_families=families,
            per_family_counts=_parse_family_counts(args.counts),
        )
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "check-reminders":
        check_date = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
        actions = mgr.due_reminders_for_date(check_date)
        output = []
        for act in actions:
            item = asdict(act)
            if args.write_html_dir:
                args.write_html_dir.mkdir(parents=True, exist_ok=True)
                safe_name = act.reminder_key.replace(":", "_") + ".html"
                html_path = args.write_html_dir / safe_name
                html_path.write_text(act.html_body, encoding="utf-8")
                item["html_file"] = str(html_path)
            item.pop("html_body", None)
            output.append(item)
        print(json.dumps({"date": check_date.isoformat(), "reminders_due": output}, indent=2))
        return 0

    if args.command == "render-group-reminder":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(mgr.render_group_ledger_email_html(headline=args.headline), encoding="utf-8")
        print(json.dumps({"status": "rendered", "path": str(args.out)}))
        return 0

    if args.command == "mark-reminder-sent":
        mgr.mark_reminder_sent(args.key, mode=args.mode, note=args.note)
        print(json.dumps({"status": "recorded", "reminder_key": args.key, "mode": args.mode}))
        return 0

    if args.command == "propose-change":
        result = mgr.propose_activity_change(
            activity_id=args.activity_id,
            proposed_by=args.proposed_by,
            summary=args.summary,
            proposed_date=args.proposed_date,
            cost_impact=args.cost_impact,
            source_message_id=args.message_id,
        )
        if args.write_html and "draft_html" in result:
            args.write_html.parent.mkdir(parents=True, exist_ok=True)
            args.write_html.write_text(result["draft_html"], encoding="utf-8")
            result["draft_html_file"] = str(args.write_html)
        result.pop("draft_html", None)
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "render-dashboard":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(mgr.render_dashboard_html(), encoding="utf-8")
        print(json.dumps({"status": "rendered", "path": str(args.out)}))
        return 0

    if args.command == "export-excel":
        path = export_ledger_workbook(mgr, args.out)
        print(json.dumps({"status": "exported", "path": str(path)}))
        return 0

    if args.command == "upsert-activity":
        result = mgr.upsert_activity(
            activity_id=args.activity_id,
            date_str=args.date,
            title=args.title,
            time_slot=args.time_slot,
            category=args.category,
            status=args.status,
            location=args.location,
            estimated_cost=args.estimated_cost,
            notes=args.notes,
            day_label=args.day_label,
        )
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "remove-activity":
        result = mgr.remove_activity(args.activity_id)
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "set-drive-sheet":
        result = mgr.set_drive_sheet_id(args.file_id, web_url=args.url)
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "analyze-email":
        from .gemini_analyzer import analyze_participant_email

        classification = analyze_participant_email(
            sender=args.sender,
            subject=args.subject,
            body=args.body,
            trip_context=mgr.plan,
        )
        print(classification.model_dump_json(indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
