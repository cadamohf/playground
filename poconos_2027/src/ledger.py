"""Core deposit ledger, dynamic house/excursion cost model, and HTML email/dashboard renderer."""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ACTIVE_COST_STATUSES = {"tbd_estimate", "confirmed", "approved"}


@dataclass(frozen=True)
class ReminderAction:
    family_id: str
    family_name: str
    recipients: list[str]
    installment_id: str
    installment_label: str
    due_date: str
    days_until_due: int
    amount_due_now: float
    total_paid: float
    total_share: float
    remaining_balance: float
    reminder_key: str
    subject: str
    html_body: str


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")
    return slug or "excursion"


class TripLedgerManager:
    """Manages trip plan state, dynamic house/excursion costs, deposits, and reminders."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.plan_path = self.data_dir / "trip_plan.json"
        self.ledger_path = self.data_dir / "ledger.json"
        self.plan = load_json(self.plan_path)
        self.ledger = load_json(self.ledger_path)

    def save(self) -> None:
        self.ledger["last_updated_utc"] = utc_now_iso()
        save_json(self.plan_path, self.plan)
        save_json(self.ledger_path, self.ledger)

    def find_family_by_email(self, email: str) -> dict[str, Any] | None:
        target = email.strip().lower()
        for fam in self.plan["families"]:
            if any(addr.strip().lower() == target for addr in fam["emails"]):
                return fam
        return None

    def get_family(self, family_id: str) -> dict[str, Any]:
        for fam in self.plan["families"]:
            if fam["family_id"] == family_id:
                return fam
        raise ValueError(f"Unknown family_id: {family_id}")

    def _family_map(self) -> dict[str, dict[str, Any]]:
        return {fam["family_id"]: fam for fam in self.plan["families"]}

    def compute_cost_item_shares(self, item: dict[str, Any]) -> dict[str, Any]:
        """Compute per-family dollar breakdown for a single lodging/pool/excursion item."""
        families = self.plan["families"]
        all_ids = [f["family_id"] for f in families]
        participants = item.get("participating_families") or all_ids
        participants = [fid for fid in all_ids if fid in participants]
        method = item.get("split_method", "equal_per_family")

        shares: dict[str, float] = {fid: 0.0 for fid in all_ids}
        if not participants:
            return {"total_cost": 0.0, "family_shares": shares}

        if method == "equal_per_family":
            total = round(float(item.get("total_cost") or 0.0), 2)
            base = round(total / len(participants), 2)
            running = 0.0
            for idx, fid in enumerate(participants):
                if idx == len(participants) - 1:
                    shares[fid] = round(total - running, 2)
                else:
                    shares[fid] = base
                    running = round(running + base, 2)
            return {"total_cost": total, "family_shares": shares}

        if method == "per_person":
            fam_map = self._family_map()
            total_people = sum(int(fam_map[fid]["size"]) for fid in participants)
            if total_people <= 0:
                return {"total_cost": 0.0, "family_shares": shares}
            if item.get("unit_cost") is not None:
                unit = float(item["unit_cost"])
                for fid in participants:
                    shares[fid] = round(unit * int(fam_map[fid]["size"]), 2)
                total = round(sum(shares.values()), 2)
                return {"total_cost": total, "family_shares": shares}
            total = round(float(item.get("total_cost") or 0.0), 2)
            running = 0.0
            for idx, fid in enumerate(participants):
                if idx == len(participants) - 1:
                    shares[fid] = round(total - running, 2)
                else:
                    amt = round(total * (int(fam_map[fid]["size"]) / total_people), 2)
                    shares[fid] = amt
                    running = round(running + amt, 2)
            return {"total_cost": total, "family_shares": shares}

        if method == "per_family_counts":
            counts = item.get("per_family_counts") or {}
            unit = float(item.get("unit_cost") or 0.0)
            for fid in participants:
                qty = int(counts.get(fid, 0))
                shares[fid] = round(unit * qty, 2)
            total = round(sum(shares.values()), 2)
            return {"total_cost": total, "family_shares": shares}

        if method == "flat_per_family":
            unit = round(float(item.get("unit_cost") or 0.0), 2)
            for fid in participants:
                shares[fid] = unit
            total = round(sum(shares.values()), 2)
            return {"total_cost": total, "family_shares": shares}

        raise ValueError(f"Unsupported split_method: {method}")

    def cost_breakdown(self) -> dict[str, Any]:
        """Return itemized active + pending costs and per-family totals."""
        items = self.plan.get("cost_items", [])
        family_totals: dict[str, float] = {f["family_id"]: 0.0 for f in self.plan["families"]}
        enriched_items: list[dict[str, Any]] = []
        active_total = 0.0
        pending_total = 0.0
        house_status = "tbd_estimate"

        for item in items:
            calc = self.compute_cost_item_shares(item)
            is_active = item.get("status") in ACTIVE_COST_STATUSES
            if item.get("item_id") == "house_lodging":
                house_status = str(item.get("status") or "tbd_estimate")
            if is_active:
                active_total = round(active_total + calc["total_cost"], 2)
                for fid, amt in calc["family_shares"].items():
                    family_totals[fid] = round(family_totals[fid] + amt, 2)
            elif item.get("status") == "pending_group_decision":
                pending_total = round(pending_total + calc["total_cost"], 2)

            enriched_items.append({
                **item,
                "included_in_totals": is_active,
                "computed_total": calc["total_cost"],
                "family_shares": calc["family_shares"],
            })

        return {
            "house_selected": bool(self.plan.get("location", {}).get("house_selected", False)),
            "selected_house_name": self.plan.get("location", {}).get("selected_house_name"),
            "house_cost_status": house_status,
            "active_total": active_total,
            "pending_optional_total": pending_total,
            "family_totals": family_totals,
            "items": enriched_items,
        }

    def recalculate_shares_and_installments(self) -> dict[str, Any]:
        """Recompute family shares and remaining unpaid installments from active cost_items."""
        if not self.plan.get("cost_items"):
            return self.group_summary()

        breakdown = self.cost_breakdown()
        schedule_template = self.plan.get("installment_schedule") or [
            {"id": "q1_2027", "label": "Q1 Installment", "due_date": "2027-03-01"},
            {"id": "q2_2027", "label": "Q2 Installment", "due_date": "2027-06-01"},
            {"id": "q3_2027", "label": "Q3 Installment", "due_date": "2027-09-01"},
            {"id": "q4_2027", "label": "Final Installment", "due_date": "2027-11-01"},
        ]

        for fam in self.plan["families"]:
            fid = fam["family_id"]
            new_total_share = round(float(breakdown["family_totals"][fid]), 2)
            fam["total_share"] = new_total_share

            starter_req = round(float(fam.get("starter_deposit", 150.0)), 2)
            target_installments_total = round(max(0.0, new_total_share - starter_req), 2)

            # Determine which existing installments are already paid so we never rewrite paid milestones.
            verified_deposits = [
                d for d in self.ledger["deposits"]
                if d["family_id"] == fid and d.get("verified", True)
            ]
            total_paid = round(sum(float(d["amount"]) for d in verified_deposits), 2)
            credit_after_starter = round(max(0.0, total_paid - starter_req), 2)

            existing_insts = fam.get("installments") or [
                {**tpl, "amount": 0.0} for tpl in schedule_template
            ]

            locked_indices: set[int] = set()
            locked_total = 0.0
            remaining_credit = credit_after_starter
            for idx, inst in enumerate(existing_insts):
                old_amt = round(float(inst.get("amount", 0.0)), 2)
                if old_amt > 0 and remaining_credit >= old_amt:
                    locked_indices.add(idx)
                    locked_total = round(locked_total + old_amt, 2)
                    remaining_credit = round(remaining_credit - old_amt, 2)
                else:
                    break

            unpaid_indices = [i for i in range(len(existing_insts)) if i not in locked_indices]
            remaining_to_schedule = round(max(0.0, target_installments_total - locked_total), 2)

            if unpaid_indices:
                count = len(unpaid_indices)
                # Use whole-dollar base if evenly clean or > $1, putting remainder on the last unpaid installment.
                per_inst = float(math.floor(remaining_to_schedule / count))
                if per_inst == 0 and remaining_to_schedule > 0:
                    per_inst = round(remaining_to_schedule / count, 2)
                allocated = 0.0
                for pos, idx in enumerate(unpaid_indices):
                    if pos == count - 1:
                        amt = round(max(0.0, remaining_to_schedule - allocated), 2)
                    else:
                        amt = round(per_inst, 2)
                        allocated = round(allocated + amt, 2)
                    existing_insts[idx]["amount"] = amt
            fam["installments"] = existing_insts

        self.plan["budget"]["estimated_group_midpoint"] = breakdown["active_total"]
        self.plan["budget"]["house_cost_status"] = breakdown["house_cost_status"]
        return self.group_summary()

    def set_house(
        self,
        name: str,
        total_cost: float,
        split_method: str = "equal_per_family",
        status: str = "confirmed",
        url: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Set or update the chosen Poconos house/cabin and recalculate all family balances."""
        if total_cost <= 0:
            raise ValueError("House total_cost must be positive.")
        if status not in ("tbd_estimate", "confirmed"):
            raise ValueError("House status must be 'tbd_estimate' or 'confirmed'.")

        items = self.plan.setdefault("cost_items", [])
        house_item = next((i for i in items if i.get("item_id") == "house_lodging"), None)
        if house_item is None:
            house_item = {
                "item_id": "house_lodging",
                "category": "lodging",
                "participating_families": [f["family_id"] for f in self.plan["families"]],
                "unit_cost": None,
                "per_family_counts": None,
            }
            items.insert(0, house_item)

        house_item["name"] = name
        house_item["status"] = status
        house_item["split_method"] = split_method
        house_item["total_cost"] = round(float(total_cost), 2)
        if notes is not None:
            house_item["notes"] = notes

        self.plan["location"]["house_selected"] = status == "confirmed"
        self.plan["location"]["selected_house_name"] = name if status == "confirmed" else None
        if url is not None:
            self.plan["location"]["selected_house_url"] = url

        # Automatically sync lodging activities in the daily trip schedule when house is confirmed.
        if status == "confirmed":
            for act in self.plan.get("activities", []):
                if act.get("category") == "lodging":
                    act["location"] = name
                    act["status"] = "confirmed"
                    if act.get("id") == "cabin_checkin":
                        act["estimated_cost"] = f"Confirmed: ${total_cost:,.2f} total (5 nights)"

        summary = self.recalculate_shares_and_installments()
        self.save()
        return {
            "status": "house_updated",
            "house_item": house_item,
            "group_summary": summary,
        }

    def upsert_activity(
        self,
        activity_id: str,
        date_str: str,
        title: str,
        time_slot: str = "TBD",
        category: str = "group",
        status: str = "planned",
        location: str = "TBD",
        estimated_cost: str = "TBD",
        notes: str = "",
        day_label: str | None = None,
    ) -> dict[str, Any]:
        """Add or update an activity on the daily trip schedule (synced to Excel/Google Sheet)."""
        if status not in ("confirmed", "planned", "optional", "tbd"):
            raise ValueError("Activity status must be 'confirmed', 'planned', 'optional', or 'tbd'.")
        act_date = dt.date.fromisoformat(date_str)
        check_in = dt.date.fromisoformat(self.plan["dates"]["check_in"])
        day_num = (act_date - check_in).days + 1
        computed_day_label = day_label or f"Day {day_num} ({act_date.strftime('%a')})"

        activities = self.plan.setdefault("activities", [])
        existing = next((a for a in activities if a.get("id") == activity_id), None)
        entry = {
            "id": activity_id,
            "day_label": computed_day_label,
            "date": date_str,
            "time_slot": time_slot,
            "title": title,
            "category": category,
            "status": status,
            "location": location,
            "estimated_cost": estimated_cost,
            "notes": notes,
        }
        if existing is not None:
            existing.update(entry)
            action = "updated"
        else:
            activities.append(entry)
            action = "added"

        activities.sort(key=lambda a: (a["date"], a.get("time_slot", ""), a["id"]))
        self.save()
        return {"status": f"activity_{action}", "activity": entry}

    def remove_activity(self, activity_id: str) -> dict[str, Any]:
        """Remove an activity from the daily trip schedule."""
        activities = self.plan.get("activities", [])
        before = len(activities)
        self.plan["activities"] = [a for a in activities if a.get("id") != activity_id]
        if len(self.plan["activities"]) == before:
            raise ValueError(f"Unknown activity_id: {activity_id}")
        self.save()
        return {"status": "activity_removed", "activity_id": activity_id}

    def set_drive_sheet_id(self, file_id: str, web_url: str | None = None) -> dict[str, Any]:
        """Save the live Google Sheet file ID for automatic in-place updates."""
        gd = self.ledger.setdefault("google_drive", {})
        gd["ledger_sheet_id"] = file_id
        if web_url:
            gd["ledger_sheet_url"] = web_url
        self.save()
        return {"status": "saved", "google_drive": gd}

    def add_excursion(
        self,
        name: str,
        split_method: str = "per_person",
        unit_cost: float | None = None,
        total_cost: float | None = None,
        status: str = "approved",
        participating_families: list[str] | None = None,
        per_family_counts: dict[str, int] | None = None,
        item_id: str | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Add a new ticketed excursion (approved or pending group vote) and recalculate totals."""
        if status not in ("approved", "pending_group_decision", "declined"):
            raise ValueError("Excursion status must be 'approved', 'pending_group_decision', or 'declined'.")
        if split_method in ("per_person", "per_family_counts", "flat_per_family") and unit_cost is None and total_cost is None:
            raise ValueError("Provide --unit-cost or --total-cost for this excursion.")
        if split_method == "equal_per_family" and total_cost is None:
            raise ValueError("Provide --total-cost for equal_per_family split.")

        all_ids = [f["family_id"] for f in self.plan["families"]]
        participants = participating_families or all_ids
        for fid in participants:
            self.get_family(fid)

        items = self.plan.setdefault("cost_items", [])
        slug = item_id or _slugify(name)
        existing_ids = {i["item_id"] for i in items}
        if slug in existing_ids:
            slug = f"{slug}_{len(items) + 1}"

        new_item = {
            "item_id": slug,
            "name": name,
            "category": "excursion",
            "status": status,
            "split_method": split_method,
            "total_cost": round(float(total_cost), 2) if total_cost is not None else None,
            "unit_cost": round(float(unit_cost), 2) if unit_cost is not None else None,
            "participating_families": participants,
            "per_family_counts": per_family_counts,
            "notes": notes,
        }
        items.append(new_item)
        summary = self.recalculate_shares_and_installments()
        self.save()
        return {
            "status": "excursion_added",
            "excursion": new_item,
            "computed": self.compute_cost_item_shares(new_item),
            "group_summary": summary,
        }

    def set_excursion_status(
        self,
        item_id: str,
        status: str,
        unit_cost: float | None = None,
        total_cost: float | None = None,
        participating_families: list[str] | None = None,
        per_family_counts: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        """Approve, decline, or adjust an existing excursion ticket item and recalculate totals."""
        if status not in ("approved", "pending_group_decision", "declined"):
            raise ValueError("Status must be 'approved', 'pending_group_decision', or 'declined'.")
        items = self.plan.get("cost_items", [])
        target = next((i for i in items if i.get("item_id") == item_id), None)
        if target is None:
            raise ValueError(f"Unknown cost item_id: {item_id}")

        target["status"] = status
        if unit_cost is not None:
            target["unit_cost"] = round(float(unit_cost), 2)
        if total_cost is not None:
            target["total_cost"] = round(float(total_cost), 2)
        if participating_families is not None:
            for fid in participating_families:
                self.get_family(fid)
            target["participating_families"] = participating_families
        if per_family_counts is not None:
            target["per_family_counts"] = per_family_counts

        summary = self.recalculate_shares_and_installments()
        self.save()
        return {
            "status": "excursion_updated",
            "excursion": target,
            "computed": self.compute_cost_item_shares(target),
            "group_summary": summary,
        }

    def family_summary(self, family_id: str) -> dict[str, Any]:
        fam = self.get_family(family_id)
        deposits = [
            d for d in self.ledger["deposits"]
            if d["family_id"] == family_id and d.get("verified", True)
        ]
        total_paid = round(sum(float(d["amount"]) for d in deposits), 2)
        total_share = round(float(fam["total_share"]), 2)
        remaining_total = round(max(0.0, total_share - total_paid), 2)

        # Allocate paid funds to starter deposit first, then installments in due-date order.
        credit = total_paid
        starter_req = float(fam["starter_deposit"])
        starter_paid = round(min(credit, starter_req), 2)
        credit = round(max(0.0, credit - starter_paid), 2)

        installment_statuses: list[dict[str, Any]] = []
        for inst in fam["installments"]:
            req = float(inst["amount"])
            paid_for_inst = round(min(credit, req), 2)
            credit = round(max(0.0, credit - paid_for_inst), 2)
            outstanding = round(max(0.0, req - paid_for_inst), 2)
            status = "paid" if outstanding == 0.0 else ("partial" if paid_for_inst > 0 else "unpaid")
            installment_statuses.append({
                "id": inst["id"],
                "label": inst["label"],
                "due_date": inst["due_date"],
                "amount": req,
                "paid": paid_for_inst,
                "outstanding": outstanding,
                "status": status,
            })

        return {
            "family_id": fam["family_id"],
            "name": fam["name"],
            "size": fam["size"],
            "emails": fam["emails"],
            "total_share": total_share,
            "total_paid": total_paid,
            "remaining_balance": remaining_total,
            "percent_paid": round((total_paid / total_share) * 100.0, 1) if total_share else 100.0,
            "starter_deposit_paid": starter_paid,
            "installments": installment_statuses,
            "deposits": deposits,
        }

    def deposit_log(self) -> list[dict[str, Any]]:
        """Return chronological list of all verified deposits with family names attached."""
        fam_names = {f["family_id"]: f["name"] for f in self.plan["families"]}
        rows = []
        for d in self.ledger["deposits"]:
            if not d.get("verified", True):
                continue
            rows.append({
                "deposit_id": d["deposit_id"],
                "date": d["date"],
                "family_id": d["family_id"],
                "family_name": fam_names.get(d["family_id"], d["family_id"]),
                "amount": round(float(d["amount"]), 2),
                "method": d.get("method", "Manual"),
                "note": d.get("note", ""),
                "verified": bool(d.get("verified", True)),
            })
        rows.sort(key=lambda r: (r["date"], r["deposit_id"]))
        return rows

    def group_summary(self) -> dict[str, Any]:
        families = [self.family_summary(f["family_id"]) for f in self.plan["families"]]
        total_target = round(sum(f["total_share"] for f in families), 2)
        total_collected = round(sum(f["total_paid"] for f in families), 2)
        total_remaining = round(sum(f["remaining_balance"] for f in families), 2)
        breakdown = self.cost_breakdown()
        return {
            "trip_title": self.plan["title"],
            "dates": self.plan["dates"],
            "house_selected": breakdown["house_selected"],
            "selected_house_name": breakdown["selected_house_name"],
            "house_cost_status": breakdown["house_cost_status"],
            "total_target": total_target,
            "total_collected": total_collected,
            "total_remaining": total_remaining,
            "percent_collected": round((total_collected / total_target) * 100.0, 1) if total_target else 100.0,
            "families": families,
            "deposit_log": self.deposit_log(),
            "cost_breakdown": breakdown,
            "pending_activity_proposals": [
                p for p in self.ledger["activity_change_proposals"]
                if p.get("status") == "pending_approval"
            ],
        }

    def record_deposit(
        self,
        family_id: str,
        amount: float,
        date_str: str | None = None,
        method: str = "Manual",
        note: str = "",
        source_message_id: str | None = None,
        verified: bool = True,
    ) -> dict[str, Any]:
        self.get_family(family_id)  # Validate family_id
        if amount <= 0:
            raise ValueError("Deposit amount must be positive.")

        if source_message_id:
            for existing in self.ledger["deposits"]:
                if existing.get("source_message_id") == source_message_id:
                    return {"status": "duplicate_ignored", "deposit": existing}

        deposit_date = date_str or dt.date.today().isoformat()
        deposit_id = f"dep_{family_id}_{deposit_date.replace('-', '')}_{len(self.ledger['deposits']) + 1}"
        entry = {
            "deposit_id": deposit_id,
            "family_id": family_id,
            "amount": round(float(amount), 2),
            "date": deposit_date,
            "method": method,
            "note": note,
            "source_message_id": source_message_id,
            "verified": verified,
        }
        self.ledger["deposits"].append(entry)
        if source_message_id and source_message_id not in self.ledger["processed_gmail_message_ids"]:
            self.ledger["processed_gmail_message_ids"].append(source_message_id)
        self.save()
        return {"status": "recorded", "deposit": entry, "family_summary": self.family_summary(family_id)}

    def due_reminders_for_date(self, today: dt.date) -> list[ReminderAction]:
        policy = self.plan["automation_policy"]["payment_reminders"]
        days_before = set(policy.get("days_before_due", [14, 3, 0]))
        days_overdue = set(-abs(d) for d in policy.get("days_overdue_followup", [2, 7]))
        trigger_offsets = days_before | days_overdue

        already_sent = {r["reminder_key"] for r in self.ledger["sent_reminders"]}
        actions: list[ReminderAction] = []

        for fam in self.plan["families"]:
            summary = self.family_summary(fam["family_id"])
            for inst in summary["installments"]:
                if inst["outstanding"] <= 0:
                    continue
                due_dt = dt.date.fromisoformat(inst["due_date"])
                delta_days = (due_dt - today).days
                if delta_days not in trigger_offsets:
                    continue
                reminder_key = f"{fam['family_id']}:{inst['id']}:{delta_days}"
                if reminder_key in already_sent:
                    continue

                if delta_days > 0:
                    urgency = f"Due in {delta_days} days ({inst['due_date']})"
                    subject = f"[Poconos 2027] Reminder: {inst['label']} (${inst['outstanding']:,.2f}) due {inst['due_date']}"
                elif delta_days == 0:
                    urgency = f"Due TODAY ({inst['due_date']})"
                    subject = f"[Poconos 2027] Due Today: {inst['label']} (${inst['outstanding']:,.2f})"
                else:
                    overdue_days = abs(delta_days)
                    urgency = f"Past due by {overdue_days} days (was due {inst['due_date']})"
                    subject = f"[Poconos 2027] Follow-Up: {inst['label']} (${inst['outstanding']:,.2f}) past due"

                html_body = self.render_payment_reminder_html(summary, inst, urgency)
                actions.append(
                    ReminderAction(
                        family_id=fam["family_id"],
                        family_name=fam["name"],
                        recipients=list(fam["emails"]),
                        installment_id=inst["id"],
                        installment_label=inst["label"],
                        due_date=inst["due_date"],
                        days_until_due=delta_days,
                        amount_due_now=inst["outstanding"],
                        total_paid=summary["total_paid"],
                        total_share=summary["total_share"],
                        remaining_balance=summary["remaining_balance"],
                        reminder_key=reminder_key,
                        subject=subject,
                        html_body=html_body,
                    )
                )
        return actions

    def mark_reminder_sent(self, reminder_key: str, mode: str = "sent", note: str = "") -> None:
        if any(r["reminder_key"] == reminder_key for r in self.ledger["sent_reminders"]):
            return
        self.ledger["sent_reminders"].append({
            "reminder_key": reminder_key,
            "timestamp_utc": utc_now_iso(),
            "mode": mode,
            "note": note,
        })
        self.save()

    def propose_activity_change(
        self,
        activity_id: str | None,
        proposed_by: str,
        summary: str,
        proposed_date: str | None = None,
        cost_impact: str | None = None,
        source_message_id: str | None = None,
    ) -> dict[str, Any]:
        if source_message_id:
            for existing in self.ledger["activity_change_proposals"]:
                if existing.get("source_message_id") == source_message_id:
                    return {"status": "duplicate_ignored", "proposal": existing}

        proposal_id = f"chg_{len(self.ledger['activity_change_proposals']) + 1:03d}"
        proposal = {
            "proposal_id": proposal_id,
            "activity_id": activity_id,
            "proposed_by": proposed_by,
            "summary": summary,
            "proposed_date": proposed_date,
            "cost_impact": cost_impact or "TBD",
            "status": "pending_approval",
            "created_utc": utc_now_iso(),
            "source_message_id": source_message_id,
        }
        self.ledger["activity_change_proposals"].append(proposal)
        if source_message_id and source_message_id not in self.ledger["processed_gmail_message_ids"]:
            self.ledger["processed_gmail_message_ids"].append(source_message_id)
        self.save()
        return {
            "status": "proposal_created",
            "proposal": proposal,
            "draft_subject": f"[Poconos 2027] Proposed Activity Update ({proposal_id}): {summary[:60]}",
            "draft_html": self.render_activity_change_draft_html(proposal),
        }

    def _render_who_paid_section_html(self, group: dict[str, Any]) -> str:
        """Render an inline-CSS HTML 'Who Paid So Far' group ledger section for emails."""
        family_rows = []
        for f in group["families"]:
            next_due = next((i for i in f["installments"] if i["outstanding"] > 0), None)
            next_str = f"{next_due['due_date']} (${next_due['outstanding']:,.2f})" if next_due else "Paid in Full"
            family_rows.append(
                f"<tr>"
                f"<td style='padding:7px 10px;border:1px solid #dadce0;'><strong>{html.escape(f['name'])}</strong> ({f['size']} guests)</td>"
                f"<td style='padding:7px 10px;border:1px solid #dadce0;text-align:right;color:#137333;font-weight:600;'>${f['total_paid']:,.2f}</td>"
                f"<td style='padding:7px 10px;border:1px solid #dadce0;text-align:right;'>${f['total_share']:,.2f}</td>"
                f"<td style='padding:7px 10px;border:1px solid #dadce0;text-align:right;'>${f['remaining_balance']:,.2f}</td>"
                f"<td style='padding:7px 10px;border:1px solid #dadce0;'>{html.escape(next_str)}</td>"
                f"</tr>"
            )

        log_rows = []
        for dep in group["deposit_log"]:
            log_rows.append(
                f"<tr>"
                f"<td style='padding:6px 10px;border:1px solid #dadce0;white-space:nowrap;'>{html.escape(dep['date'])}</td>"
                f"<td style='padding:6px 10px;border:1px solid #dadce0;'>{html.escape(dep['family_name'])}</td>"
                f"<td style='padding:6px 10px;border:1px solid #dadce0;text-align:right;color:#137333;font-weight:600;'>${dep['amount']:,.2f}</td>"
                f"<td style='padding:6px 10px;border:1px solid #dadce0;'>{html.escape(dep['method'])}</td>"
                f"<td style='padding:6px 10px;border:1px solid #dadce0;color:#5f6368;'>{html.escape(dep['note'])}</td>"
                f"</tr>"
            )

        house_banner = (
            f"House Selected: <strong>{html.escape(str(group['selected_house_name']))}</strong>"
            if group["house_selected"]
            else "<strong>House Status: TBD (Placeholder Estimate)</strong> — Balances automatically adjust once we pick our house and finalize optional excursion tickets."
        )

        return f"""
  <h3 style="color:#1a73e8;margin:22px 0 8px 0;">Group Deposit Ledger — Who Paid So Far</h3>
  <p style="margin:0 0 10px 0;font-size:13px;background:#fef7e0;border:1px solid #fde293;padding:8px 12px;border-radius:6px;color:#5f4300;">
    {house_banner}
  </p>
  <table style="border-collapse:collapse;width:100%;font-size:13px;margin-bottom:14px;">
    <thead>
      <tr style="background:#f1f3f4;">
        <th style="padding:7px 10px;border:1px solid #dadce0;text-align:left;">Family</th>
        <th style="padding:7px 10px;border:1px solid #dadce0;text-align:right;">Paid So Far</th>
        <th style="padding:7px 10px;border:1px solid #dadce0;text-align:right;">Est. Total</th>
        <th style="padding:7px 10px;border:1px solid #dadce0;text-align:right;">Remaining</th>
        <th style="padding:7px 10px;border:1px solid #dadce0;text-align:left;">Next Due</th>
      </tr>
    </thead>
    <tbody>
      {''.join(family_rows)}
      <tr style="background:#f8f9fa;font-weight:700;">
        <td style="padding:7px 10px;border:1px solid #dadce0;">Group Total ({len(group['families'])} Families)</td>
        <td style="padding:7px 10px;border:1px solid #dadce0;text-align:right;color:#137333;">${group['total_collected']:,.2f}</td>
        <td style="padding:7px 10px;border:1px solid #dadce0;text-align:right;">${group['total_target']:,.2f}</td>
        <td style="padding:7px 10px;border:1px solid #dadce0;text-align:right;">${group['total_remaining']:,.2f}</td>
        <td style="padding:7px 10px;border:1px solid #dadce0;">{group['percent_collected']}% pooled</td>
      </tr>
    </tbody>
  </table>

  <p style="margin:8px 0 6px 0;font-size:13px;font-weight:600;color:#3c4043;">Recorded Payments Log:</p>
  <table style="border-collapse:collapse;width:100%;font-size:12px;margin-bottom:16px;">
    <thead>
      <tr style="background:#f1f3f4;">
        <th style="padding:6px 10px;border:1px solid #dadce0;text-align:left;">Date</th>
        <th style="padding:6px 10px;border:1px solid #dadce0;text-align:left;">Family</th>
        <th style="padding:6px 10px;border:1px solid #dadce0;text-align:right;">Amount</th>
        <th style="padding:6px 10px;border:1px solid #dadce0;text-align:left;">Method</th>
        <th style="padding:6px 10px;border:1px solid #dadce0;text-align:left;">Note</th>
      </tr>
    </thead>
    <tbody>
      {''.join(log_rows)}
    </tbody>
  </table>"""

    def render_payment_reminder_html(
        self,
        family_summary: dict[str, Any],
        installment: dict[str, Any],
        urgency: str,
    ) -> str:
        rows = []
        for item in family_summary["installments"]:
            badge_bg = "#e6f4ea" if item["status"] == "paid" else ("#fef7e0" if item["status"] == "partial" else "#fce8e6")
            badge_fg = "#137333" if item["status"] == "paid" else ("#b06000" if item["status"] == "partial" else "#c5221f")
            rows.append(
                f"<tr>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;'>{html.escape(item['label'])}</td>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;'>{html.escape(item['due_date'])}</td>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;text-align:right;'>${item['amount']:,.2f}</td>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;text-align:right;'>${item['paid']:,.2f}</td>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;text-align:center;'>"
                f"<span style='background:{badge_bg};color:{badge_fg};padding:2px 8px;border-radius:10px;font-size:12px;font-weight:600;'>"
                f"{item['status'].upper()}</span></td>"
                f"</tr>"
            )
        rows_html = "\n".join(rows)

        include_group = self.plan.get("automation_policy", {}).get("payment_reminders", {}).get(
            "include_group_who_paid_ledger", True
        )
        group_section = self._render_who_paid_section_html(self.group_summary()) if include_group else ""

        return f"""<!DOCTYPE html>
<html>
<body style="font-family:Arial,Helvetica,sans-serif;color:#202124;line-height:1.5;max-width:680px;">
  <h2 style="color:#1a73e8;margin-bottom:4px;">2027 Poconos Winter Trip — Payment Reminder</h2>
  <p style="margin-top:0;color:#5f6368;">Three Families, One Roof &bull; Dec 16–21, 2027</p>
  <p>Hi <strong>{html.escape(family_summary['name'])}</strong>,</p>
  <p>Quick reminder for your upcoming quarterly deposit milestone:</p>
  <div style="background:#f8f9fa;border-left:4px solid #1a73e8;padding:12px 16px;margin:16px 0;">
    <strong>{html.escape(installment['label'])}</strong> &mdash; <strong>${installment['outstanding']:,.2f}</strong><br/>
    <span style="color:#d93025;font-weight:600;">{html.escape(urgency)}</span>
  </div>
  <p>
    <strong>Your Paid to Date:</strong> ${family_summary['total_paid']:,.2f} of ${family_summary['total_share']:,.2f}
    ({family_summary['percent_paid']}%) &bull;
    <strong>Remaining Balance:</strong> ${family_summary['remaining_balance']:,.2f}
  </p>
  <table style="border-collapse:collapse;width:100%;font-size:14px;margin:16px 0;">
    <thead>
      <tr style="background:#f1f3f4;">
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:left;">Milestone</th>
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:left;">Due Date</th>
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:right;">Scheduled</th>
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:right;">Paid</th>
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:center;">Status</th>
      </tr>
    </thead>
    <tbody>
      {rows_html}
    </tbody>
  </table>
  {group_section}
  <p style="font-size:13px;color:#5f6368;">
    Once you send your deposit, just reply to this email with the amount and payment method (e.g., Zelle/Venmo)
    so our trip tracker automatically logs it and updates everyone's ledger.
  </p>
</body>
</html>"""

    def render_group_ledger_email_html(
        self,
        headline: str = "Who Paid So Far & Upcoming Q1 Deposit Reminder (Due March 1, 2027)",
    ) -> str:
        """Render a group-wide pre-payment status email with Who Paid ledger + House/Excursion breakdown."""
        group = self.group_summary()
        breakdown = group["cost_breakdown"]
        who_paid_html = self._render_who_paid_section_html(group)

        cost_rows = []
        for item in breakdown["items"]:
            status = item["status"]
            if status == "confirmed" or status == "approved":
                badge = "<span style='background:#e6f4ea;color:#137333;padding:2px 7px;border-radius:10px;font-size:11px;font-weight:600;'>INCLUDED</span>"
            elif status == "tbd_estimate":
                badge = "<span style='background:#fef7e0;color:#b06000;padding:2px 7px;border-radius:10px;font-size:11px;font-weight:600;'>TBD ESTIMATE</span>"
            else:
                badge = "<span style='background:#f1f3f4;color:#5f6368;padding:2px 7px;border-radius:10px;font-size:11px;font-weight:600;'>OPTIONAL / TBD</span>"

            cost_rows.append(
                f"<tr>"
                f"<td style='padding:7px 10px;border:1px solid #dadce0;'><strong>{html.escape(item['name'])}</strong><br/>"
                f"<span style='font-size:11px;color:#5f6368;'>{html.escape(item.get('notes') or '')}</span></td>"
                f"<td style='padding:7px 10px;border:1px solid #dadce0;text-align:center;'>{badge}</td>"
                f"<td style='padding:7px 10px;border:1px solid #dadce0;text-align:right;'>${item['computed_total']:,.2f}</td>"
                f"</tr>"
            )

        return f"""<!DOCTYPE html>
<html>
<body style="font-family:Arial,Helvetica,sans-serif;color:#202124;line-height:1.5;max-width:700px;">
  <h2 style="color:#1a73e8;margin-bottom:4px;">2027 Poconos Winter Trip — Group Deposit Ledger</h2>
  <p style="margin-top:0;color:#5f6368;">Three Families, One Roof &bull; Dec 16–21, 2027 &bull; {html.escape(headline)}</p>
  <p>Hi everyone,</p>
  <p>
    Ahead of our first quarterly payment milestone (<strong>March 1, 2027</strong>), here is the live ledger of
    <strong>who has paid so far</strong>, plus our current cost estimates. All three families have already sent their
    <strong>$150 starter deposit ($450 pooled so far)</strong>!
  </p>
  {who_paid_html}
  <h3 style="color:#1a73e8;margin:20px 0 8px 0;">Current Cost Items (House TBD &amp; Excursion Tickets)</h3>
  <table style="border-collapse:collapse;width:100%;font-size:13px;margin-bottom:16px;">
    <thead>
      <tr style="background:#f1f3f4;">
        <th style="padding:7px 10px;border:1px solid #dadce0;text-align:left;">Cost Item</th>
        <th style="padding:7px 10px;border:1px solid #dadce0;text-align:center;">Status</th>
        <th style="padding:7px 10px;border:1px solid #dadce0;text-align:right;">Group Est.</th>
      </tr>
    </thead>
    <tbody>
      {''.join(cost_rows)}
    </tbody>
  </table>
  <p style="font-size:13px;color:#5f6368;">
    Once we lock in our house and vote on any extra excursion tickets (like snow tubing, skiing, or winery flights),
    remaining quarterly installments will automatically rebalance — and your already-paid deposits always stay credited.
    Reply to this thread anytime with payment confirmations or house/excursion votes!
  </p>
</body>
</html>"""

    def render_activity_change_draft_html(self, proposal: dict[str, Any]) -> str:
        return f"""<!DOCTYPE html>
<html>
<body style="font-family:Arial,Helvetica,sans-serif;color:#202124;line-height:1.5;max-width:640px;">
  <h2 style="color:#1a73e8;margin-bottom:4px;">2027 Poconos Winter Trip — Activity Update</h2>
  <p style="margin-top:0;color:#5f6368;">Draft for Organizer Review &bull; Proposal ID: {html.escape(proposal['proposal_id'])}</p>
  <p>Hi everyone,</p>
  <p>We have a proposed update to our December 16–21, 2027 Poconos itinerary:</p>
  <table style="border-collapse:collapse;width:100%;font-size:14px;margin:16px 0;">
    <tr>
      <th style="padding:8px 12px;border:1px solid #dadce0;background:#f1f3f4;text-align:left;width:160px;">Proposed By</th>
      <td style="padding:8px 12px;border:1px solid #dadce0;">{html.escape(proposal['proposed_by'])}</td>
    </tr>
    <tr>
      <th style="padding:8px 12px;border:1px solid #dadce0;background:#f1f3f4;text-align:left;">Summary</th>
      <td style="padding:8px 12px;border:1px solid #dadce0;">{html.escape(proposal['summary'])}</td>
    </tr>
    <tr>
      <th style="padding:8px 12px;border:1px solid #dadce0;background:#f1f3f4;text-align:left;">Target Date</th>
      <td style="padding:8px 12px;border:1px solid #dadce0;">{html.escape(str(proposal.get('proposed_date') or 'TBD'))}</td>
    </tr>
    <tr>
      <th style="padding:8px 12px;border:1px solid #dadce0;background:#f1f3f4;text-align:left;">Estimated Cost Impact</th>
      <td style="padding:8px 12px;border:1px solid #dadce0;">{html.escape(str(proposal.get('cost_impact') or 'TBD'))}</td>
    </tr>
  </table>
  <p>Reply-all with your thoughts so we can lock it in and update the group calendar!</p>
</body>
</html>"""

    def render_dashboard_html(self) -> str:
        group = self.group_summary()
        breakdown = group["cost_breakdown"]
        family_rows = []
        for f in group["families"]:
            next_due = next((i for i in f["installments"] if i["outstanding"] > 0), None)
            next_due_str = f"{next_due['due_date']} (${next_due['outstanding']:,.2f})" if next_due else "Paid in Full"
            family_rows.append(
                f"<tr>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;'><strong>{html.escape(f['name'])}</strong><br/>"
                f"<span style='font-size:12px;color:#5f6368;'>{html.escape(', '.join(f['emails']))}</span></td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;text-align:center;'>{f['size']}</td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;text-align:right;'>${f['total_share']:,.2f}</td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;text-align:right;color:#137333;font-weight:600;'>${f['total_paid']:,.2f}</td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;text-align:right;'>${f['remaining_balance']:,.2f}</td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;'>{html.escape(next_due_str)}</td>"
                f"</tr>"
            )

        cost_rows = []
        for item in breakdown["items"]:
            st = item["status"]
            if st in ("confirmed", "approved"):
                pill = "<span style='background:#e6f4ea;color:#137333;padding:2px 8px;border-radius:10px;font-size:12px;font-weight:600;'>INCLUDED</span>"
            elif st == "tbd_estimate":
                pill = "<span style='background:#fef7e0;color:#b06000;padding:2px 8px;border-radius:10px;font-size:12px;font-weight:600;'>TBD ESTIMATE</span>"
            else:
                pill = "<span style='background:#f1f3f4;color:#5f6368;padding:2px 8px;border-radius:10px;font-size:12px;font-weight:600;'>OPTIONAL / PENDING</span>"
            cost_rows.append(
                f"<tr>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;'><strong>{html.escape(item['name'])}</strong><br/>"
                f"<span style='font-size:12px;color:#5f6368;'>{html.escape(item.get('notes') or '')}</span></td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;text-align:center;'>{pill}</td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;text-align:right;'>${item['family_shares'].get('dambroise', 0.0):,.2f}</td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;text-align:right;'>${item['family_shares'].get('adamoh_faniyan', 0.0):,.2f}</td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;text-align:right;'>${item['family_shares'].get('gilbert_colon', 0.0):,.2f}</td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;text-align:right;font-weight:600;'>${item['computed_total']:,.2f}</td>"
                f"</tr>"
            )

        deposit_rows = []
        for dep in group["deposit_log"]:
            deposit_rows.append(
                f"<tr>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;white-space:nowrap;'>{html.escape(dep['date'])}</td>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;'>{html.escape(dep['family_name'])}</td>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;text-align:right;color:#137333;font-weight:600;'>${dep['amount']:,.2f}</td>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;'>{html.escape(dep['method'])}</td>"
                f"<td style='padding:8px 12px;border:1px solid #dadce0;'>{html.escape(dep['note'])}</td>"
                f"</tr>"
            )

        activity_rows = []
        for act in self.plan["activities"]:
            activity_rows.append(
                f"<tr>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;white-space:nowrap;'>{html.escape(act['date'])}</td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;'><strong>{html.escape(act['title'])}</strong><br/>"
                f"<span style='font-size:12px;color:#5f6368;'>{html.escape(act['notes'])}</span></td>"
                f"<td style='padding:10px 12px;border:1px solid #dadce0;'>{html.escape(act['estimated_cost'])}</td>"
                f"</tr>"
            )

        house_status_banner = (
            f"<div style='background:#e6f4ea;border:1px solid #ceead6;border-radius:8px;padding:12px 16px;margin:12px 0;color:#137333;'>"
            f"<strong>House Confirmed:</strong> {html.escape(str(group['selected_house_name']))}</div>"
            if group["house_selected"]
            else "<div style='background:#fef7e0;border:1px solid #fde293;border-radius:8px;padding:12px 16px;margin:12px 0;color:#7a4f01;'>"
            "<strong>House Not Decided Yet (Placeholder Estimate):</strong> Once the group picks a house or approves excursion tickets, all family totals and remaining installments recalculate automatically.</div>"
        )

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>{html.escape(self.plan['title'])}</title>
</head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;color:#202124;max-width:960px;margin:24px auto;padding:0 16px;line-height:1.5;">
  <h1 style="color:#1a73e8;margin-bottom:4px;">{html.escape(self.plan['title'])}</h1>
  <p style="margin-top:0;color:#5f6368;">
    <strong>Dec 16 – Dec 21, 2027</strong> (5 Nights, Thu–Tue) &bull;
    14 Guests (6 Adults, 8 Kids) &bull;
    Mount Pocono / Long Pond / Tannersville, PA<br/>
    Last Updated: {html.escape(self.ledger['last_updated_utc'])}
  </p>

  {house_status_banner}

  <div style="display:flex;gap:16px;flex-wrap:wrap;margin:20px 0;">
    <div style="flex:1;min-width:180px;background:#f8f9fa;border:1px solid #dadce0;border-radius:8px;padding:14px;">
      <div style="font-size:12px;color:#5f6368;text-transform:uppercase;">Current Group Target</div>
      <div style="font-size:24px;font-weight:700;">${group['total_target']:,.2f}</div>
    </div>
    <div style="flex:1;min-width:180px;background:#e6f4ea;border:1px solid #ceead6;border-radius:8px;padding:14px;">
      <div style="font-size:12px;color:#137333;text-transform:uppercase;">Collected ({group['percent_collected']}%)</div>
      <div style="font-size:24px;font-weight:700;color:#137333;">${group['total_collected']:,.2f}</div>
    </div>
    <div style="flex:1;min-width:180px;background:#fef7e0;border:1px solid #fde293;border-radius:8px;padding:14px;">
      <div style="font-size:12px;color:#b06000;text-transform:uppercase;">Remaining Before Dec 2027</div>
      <div style="font-size:24px;font-weight:700;color:#b06000;">${group['total_remaining']:,.2f}</div>
    </div>
  </div>

  <h2>Family Deposit Tracker (Quarterly Milestones: Mar 1, Jun 1, Sep 1, Nov 1, 2027)</h2>
  <table style="border-collapse:collapse;width:100%;font-size:14px;margin-bottom:24px;">
    <thead>
      <tr style="background:#f1f3f4;">
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:left;">Family</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:center;">Guests</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:right;">Total Share</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:right;">Paid</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:right;">Remaining</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:left;">Next Due</th>
      </tr>
    </thead>
    <tbody>
      {''.join(family_rows)}
    </tbody>
  </table>

  <h2>Who Paid So Far (Deposit Log)</h2>
  <table style="border-collapse:collapse;width:100%;font-size:14px;margin-bottom:24px;">
    <thead>
      <tr style="background:#f1f3f4;">
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:left;">Date</th>
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:left;">Family</th>
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:right;">Amount</th>
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:left;">Method</th>
        <th style="padding:8px 12px;border:1px solid #dadce0;text-align:left;">Note</th>
      </tr>
    </thead>
    <tbody>
      {''.join(deposit_rows)}
    </tbody>
  </table>

  <h2>House &amp; Excursion Ticket Breakdown</h2>
  <table style="border-collapse:collapse;width:100%;font-size:14px;margin-bottom:24px;">
    <thead>
      <tr style="background:#f1f3f4;">
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:left;">Item</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:center;">Status</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:right;">Dambroise (6)</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:right;">Adamoh-Faniyan (4)</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:right;">Gilbert/Colon (4)</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:right;">Group Total</th>
      </tr>
    </thead>
    <tbody>
      {''.join(cost_rows)}
    </tbody>
  </table>

  <h2>Planned Itinerary &amp; Activities</h2>
  <table style="border-collapse:collapse;width:100%;font-size:14px;margin-bottom:24px;">
    <thead>
      <tr style="background:#f1f3f4;">
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:left;">Date</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:left;">Activity &amp; Notes</th>
        <th style="padding:10px 12px;border:1px solid #dadce0;text-align:left;">Estimated Cost</th>
      </tr>
    </thead>
    <tbody>
      {''.join(activity_rows)}
    </tbody>
  </table>
</body>
</html>"""
