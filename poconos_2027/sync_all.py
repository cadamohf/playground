#!/usr/bin/env python3
"""Zero-token deterministic sync: rebuilds Excel ledger, HTML dashboard, group reminder, and optionally syncs Google Sheet."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.excel_export import export_ledger_workbook
from src.ledger import TripLedgerManager


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic Poconos 2027 sync (0 LLM tokens)")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "output")
    parser.add_argument(
        "--push-sheet",
        action="store_true",
        help="Also sync the 5-tab workbook in-place to the live embedded Google Sheet via gdrive CLI",
    )
    args = parser.parse_args(argv)

    mgr = TripLedgerManager(args.data_dir)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    xlsx_path = export_ledger_workbook(mgr, args.out_dir / "Poconos_2027_Deposit_Ledger.xlsx")
    dash_path = args.out_dir / "Poconos_2027_Trip_Dashboard.html"
    dash_path.write_text(mgr.render_dashboard_html(), encoding="utf-8")
    grp_path = args.out_dir / "Poconos_2027_Group_Ledger_Reminder.html"
    grp_path.write_text(mgr.render_group_ledger_email_html(), encoding="utf-8")

    result = {
        "status": "synced_local",
        "excel": str(xlsx_path),
        "dashboard": str(dash_path),
        "group_reminder_html": str(grp_path),
        "google_sheet_synced": False,
    }

    if args.push_sheet:
        sheet_id = mgr.ledger.get("google_drive", {}).get("ledger_sheet_id")
        if not sheet_id:
            raise SystemExit("No ledger_sheet_id saved in data/ledger.json.")
        cmd = [
            "gdrive",
            "mutate",
            "update",
            sheet_id,
            str(xlsx_path),
            "--mime-type",
            "application/vnd.google-apps.spreadsheet",
        ]
        subprocess.run(cmd, check=True)
        result["google_sheet_synced"] = True
        result["google_sheet_id"] = sheet_id

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
