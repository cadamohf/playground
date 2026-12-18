"""Cloud Run-ready HTTP service for the 2027 Poconos Winter Trip Agent."""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .ledger import TripLedgerManager

DATA_DIR = Path(os.environ.get("TRIP_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))


class TripAgentHandler(BaseHTTPRequestHandler):
    def _send_json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, code: int, body: str) -> None:
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        mgr = TripLedgerManager(DATA_DIR)
        if self.path == "/health":
            self._send_json(200, {"status": "ok"})
        elif self.path == "/status":
            self._send_json(200, mgr.group_summary())
        elif self.path == "/dashboard":
            self._send_html(200, mgr.render_dashboard_html())
        else:
            self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if self.path == "/cron/check":
            mgr = TripLedgerManager(DATA_DIR)
            today = dt.date.today()
            reminders = [
                {k: v for k, v in asdict(r).items() if k != "html_body"}
                for r in mgr.due_reminders_for_date(today)
            ]
            self._send_json(
                200,
                {
                    "checked_date": today.isoformat(),
                    "reminders_due_count": len(reminders),
                    "reminders_due": reminders,
                },
            )
        else:
            self._send_json(404, {"error": "Not found"})


def run_server() -> None:
    port = int(os.environ.get("PORT", "8080"))
    server = HTTPServer(("0.0.0.0", port), TripAgentHandler)
    print(f"Poconos 2027 Trip Agent listening on :{port}")
    server.serve_forever()


if __name__ == "__main__":
    run_server()
