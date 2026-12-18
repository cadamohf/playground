"""Unit tests for the 2027 Poconos Winter Trip ledger, dynamic house/excursion costs, emails, and Excel export."""

from __future__ import annotations

import datetime as dt
import shutil
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from src.excel_export import export_ledger_workbook
from src.ledger import TripLedgerManager

SOURCE_DATA = Path(__file__).resolve().parent.parent / "data"


class TestTripLedger(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = Path(tempfile.mkdtemp(prefix="poconos_test_"))
        shutil.copytree(SOURCE_DATA, self.tmpdir / "data")
        self.mgr = TripLedgerManager(self.tmpdir / "data")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_initial_starter_deposits_and_quarterly_math(self) -> None:
        group = self.mgr.group_summary()
        self.assertFalse(group["house_selected"])
        self.assertEqual(group["total_target"], 7168.0)
        self.assertEqual(group["total_collected"], 450.0)
        self.assertEqual(group["total_remaining"], 6718.0)

        dambroise = self.mgr.family_summary("dambroise")
        self.assertEqual(dambroise["size"], 6)
        self.assertEqual(dambroise["remaining_balance"], 2556.0)
        self.assertEqual(sum(i["amount"] for i in dambroise["installments"]), 2556.0)

        for fam_id in ("adamoh_faniyan", "gilbert_colon"):
            fam = self.mgr.family_summary(fam_id)
            self.assertEqual(fam["size"], 4)
            self.assertEqual(fam["remaining_balance"], 2081.0)
            self.assertEqual(sum(i["amount"] for i in fam["installments"]), 2081.0)

    def test_email_lookup_uses_updated_gmail_address(self) -> None:
        self.assertIsNone(self.mgr.find_family_by_email("eddy.gilbert@outlook.com"))
        fam = self.mgr.find_family_by_email("eddy.gilbert.jr@gmail.com")
        self.assertIsNotNone(fam)
        self.assertEqual(fam["family_id"], "gilbert_colon")

    def test_record_deposit_and_idempotency(self) -> None:
        res1 = self.mgr.record_deposit(
            family_id="dambroise",
            amount=639.0,
            date_str="2027-02-20",
            method="Zelle",
            source_message_id="msg_abc123",
        )
        self.assertEqual(res1["status"], "recorded")
        self.assertEqual(res1["family_summary"]["installments"][0]["status"], "paid")
        self.assertEqual(res1["family_summary"]["remaining_balance"], 1917.0)

        # Duplicate Gmail message_id must be ignored
        res2 = self.mgr.record_deposit(
            family_id="dambroise",
            amount=639.0,
            date_str="2027-02-20",
            method="Zelle",
            source_message_id="msg_abc123",
        )
        self.assertEqual(res2["status"], "duplicate_ignored")
        self.assertEqual(self.mgr.family_summary("dambroise")["remaining_balance"], 1917.0)

    def test_dynamic_house_update_preserves_paid_installments_and_rebalances_unpaid(self) -> None:
        # Dambroise pays Q1 ($639) on March 1 before house is chosen
        self.mgr.record_deposit("dambroise", 639.0, date_str="2027-03-01", method="Zelle")

        # On March 15, group selects a $4,443 house (+$600 total = +$200 per family)
        res = self.mgr.set_house(
            name="Mount Pocono Timber Lodge",
            total_cost=4443.0,
            split_method="equal_per_family",
            status="confirmed",
        )
        self.assertEqual(res["status"], "house_updated")
        group = res["group_summary"]
        self.assertTrue(group["house_selected"])
        self.assertEqual(group["total_target"], 7768.0)

        # Dambroise: total share = 2706 + 200 = 2906; Q1 stays $639 (paid); remaining 3 installments split $2,117
        dam = self.mgr.family_summary("dambroise")
        self.assertEqual(dam["total_share"], 2906.0)
        self.assertEqual(dam["installments"][0]["amount"], 639.0)
        self.assertEqual(dam["installments"][0]["status"], "paid")
        unpaid_sum = sum(i["amount"] for i in dam["installments"][1:])
        self.assertEqual(unpaid_sum, 2117.0)
        self.assertEqual(dam["remaining_balance"], 2117.0)

        # Verify lodging activities in daily trip schedule auto-synced to chosen house name
        checkin = next(a for a in self.mgr.plan["activities"] if a["id"] == "cabin_checkin")
        self.assertEqual(checkin["location"], "Mount Pocono Timber Lodge")
        self.assertEqual(checkin["status"], "confirmed")

        # Adamoh-Faniyan (no Q1 paid yet): total share = 2231 + 200 = 2431; remaining 4 installments sum to $2,281
        af = self.mgr.family_summary("adamoh_faniyan")
        self.assertEqual(af["total_share"], 2431.0)
        self.assertEqual(sum(i["amount"] for i in af["installments"]), 2281.0)

    def test_approving_and_adding_excursion_tickets_updates_family_shares(self) -> None:
        # Approve optional Camelback Snow Tubing ($45/person: +$270 Dambroise, +$180 each 4-person family = +$630 total)
        res = self.mgr.set_excursion_status("camelback_snow_tubing", "approved")
        self.assertEqual(res["status"], "excursion_updated")
        self.assertEqual(self.mgr.family_summary("dambroise")["total_share"], 2976.0)
        self.assertEqual(self.mgr.family_summary("adamoh_faniyan")["total_share"], 2411.0)
        self.assertEqual(self.mgr.family_summary("gilbert_colon")["total_share"], 2411.0)

        # Add a custom excursion ONLY for 2 participating families with custom ticket counts
        add_res = self.mgr.add_excursion(
            name="Pocono Rocks Climbing Pass",
            split_method="per_family_counts",
            unit_cost=25.0,
            status="approved",
            participating_families=["dambroise", "adamoh_faniyan"],
            per_family_counts={"dambroise": 4, "adamoh_faniyan": 2},
        )
        self.assertEqual(add_res["status"], "excursion_added")
        self.assertEqual(self.mgr.family_summary("dambroise")["total_share"], 3076.0)
        self.assertEqual(self.mgr.family_summary("adamoh_faniyan")["total_share"], 2461.0)
        self.assertEqual(self.mgr.family_summary("gilbert_colon")["total_share"], 2411.0)

    def test_quarterly_reminder_windows_include_who_paid_ledger_and_deduplicate(self) -> None:
        # 14 days before Mar 1, 2027 is Feb 15, 2027 -> all 3 families unpaid -> 3 reminders
        feb_15 = dt.date(2027, 2, 15)
        reminders = self.mgr.due_reminders_for_date(feb_15)
        self.assertEqual(len(reminders), 3)

        # Verify each payment reminder embeds the Group "Who Paid So Far" ledger + TBD house note
        sample_html = reminders[0].html_body
        self.assertIn("Group Deposit Ledger", sample_html)
        self.assertIn("Who Paid So Far", sample_html)
        self.assertIn("$450.00", sample_html)
        self.assertIn("House Status: TBD", sample_html)

        # Verify standalone group pre-Q1 reminder HTML
        group_email = self.mgr.render_group_ledger_email_html()
        self.assertIn("Dambroise Family", group_email)
        self.assertIn("Adamoh-Faniyan Family", group_email)
        self.assertIn("Gilbert / Colon Family", group_email)
        self.assertIn("Aquatopia Indoor Waterpark Tickets", group_email)

        # Paying Dambroise Q1 removes their reminder
        self.mgr.record_deposit("dambroise", 639.0, date_str="2027-02-14", method="Zelle")
        reminders_after_pay = self.mgr.due_reminders_for_date(feb_15)
        self.assertEqual(len(reminders_after_pay), 2)
        self.assertTrue(all(r.family_id != "dambroise" for r in reminders_after_pay))

        # Marking a reminder sent prevents duplicate emails
        first = reminders_after_pay[0]
        self.mgr.mark_reminder_sent(first.reminder_key, mode="sent")
        reminders_after_mark = self.mgr.due_reminders_for_date(feb_15)
        self.assertEqual(len(reminders_after_mark), 1)

    def test_propose_activity_change_and_render_dashboard(self) -> None:
        prop = self.mgr.propose_activity_change(
            activity_id="aquatopia_waterpark",
            proposed_by="eddy.gilbert.jr@gmail.com",
            summary="Switch Monday Dec 20 waterpark to Kalahari instead of Aquatopia",
            proposed_date="2027-12-20",
            cost_impact="+$350 group total",
            source_message_id="msg_act_01",
        )
        self.assertEqual(prop["status"], "proposal_created")
        self.assertIn("Kalahari", prop["draft_html"])

        dashboard = self.mgr.render_dashboard_html()
        self.assertIn("Three Families, One Roof: 2027 Poconos Winter Plan", dashboard)
        self.assertIn("Who Paid So Far (Deposit Log)", dashboard)
        self.assertIn("House &amp; Excursion Ticket Breakdown", dashboard)

    def test_excel_workbook_export(self) -> None:
        # Update a daily schedule activity and verify Tab 5 reflects it
        up = self.mgr.upsert_activity(
            activity_id="aquatopia_waterpark",
            date_str="2027-12-20",
            title="Kalahari Indoor Waterpark (Monday Group Trip)",
            time_slot="10:00 AM - 5:00 PM",
            category="group",
            status="confirmed",
            location="Kalahari Resorts Poconos",
            estimated_cost="$65/person",
            notes="Updated after group vote.",
        )
        self.assertEqual(up["status"], "activity_updated")

        out_xlsx = self.tmpdir / "Poconos_2027_Deposit_Ledger.xlsx"
        export_ledger_workbook(self.mgr, out_xlsx)
        self.assertTrue(out_xlsx.exists())

        wb = load_workbook(out_xlsx, data_only=False)
        self.assertEqual(
            wb.sheetnames,
            [
                "Summary & Balances",
                "Who Paid (Deposit Log)",
                "House & Excursions",
                "Quarterly Schedule",
                "Daily Trip Schedule",
            ],
        )

        # Verify 3 starter $150 deposits are on Tab 2
        ws_log = wb["Who Paid (Deposit Log)"]
        amounts = [ws_log.cell(row=r, column=3).value for r in (5, 6, 7)]
        self.assertEqual(amounts, [150.0, 150.0, 150.0])
        self.assertEqual(ws_log.cell(row=8, column=3).value, "=SUM(C5:C7)")

        # Verify Summary tab links via SUMIF to the Deposit Log
        ws_sum = wb["Summary & Balances"]
        self.assertIn("SUMIF", str(ws_sum["E5"].value))

        # Verify Daily Trip Schedule tab contains the updated activity
        ws_sched = wb["Daily Trip Schedule"]
        titles = [ws_sched.cell(row=r, column=4).value for r in range(5, ws_sched.max_row + 1)]
        self.assertIn("Kalahari Indoor Waterpark (Monday Group Trip)", titles)


if __name__ == "__main__":
    unittest.main()
