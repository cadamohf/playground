---
name: poconos-trip
description: On-demand runbook for updating the 2027 Poconos Winter Trip ledger, house selection, excursion tickets, daily trip schedule, live embedded Google Sheet, and Gmail activity drafts. Load only when the user requests a Poconos trip update.
---

# Poconos 2027 On-Demand Update Runbook

All state lives in `poconos_2027/data/trip_plan.json` and `poconos_2027/data/ledger.json`.

## 1. Record a Deposit (0 LLM math)
```bash
python3 poconos_2027/run_cli.py record-deposit \
  --family <dambroise|adamoh_faniyan|gilbert_colon> \
  --amount <USD> --method <Zelle|Venmo|Cash> --note "<note>"
python3 poconos_2027/sync_all.py --push-sheet
```

## 2. Lock In Chosen House (Auto-Rebalances Unpaid Installments + Schedule)
```bash
python3 poconos_2027/run_cli.py set-house \
  --name "<House Name>" --total-cost <USD> --status confirmed --url "<URL>"
python3 poconos_2027/sync_all.py --push-sheet
```

## 3. Approve or Add Excursion Tickets
```bash
# Approve an existing optional excursion (camelback_snow_tubing, camelback_ski_lift, winery_flights)
python3 poconos_2027/run_cli.py set-excursion-status \
  --item-id <id> --status approved --unit-cost <USD>

# Or add a brand-new excursion
python3 poconos_2027/run_cli.py add-excursion \
  --name "<Name>" --split-method <per_person|equal_per_family|per_family_counts> \
  --unit-cost <USD> --status approved
python3 poconos_2027/sync_all.py --push-sheet
```

## 4. Update the Live Daily Trip Schedule (Tab 5 on Google Site)
```bash
python3 poconos_2027/run_cli.py upsert-activity \
  --id <activity_id> --date 2027-12-XX --title "<Title>" \
  --time-slot "<Time>" --status <confirmed|planned|optional|tbd> \
  --location "<Venue>" --estimated-cost "<Cost>" --notes "<Notes>"
python3 poconos_2027/sync_all.py --push-sheet
```

## 5. Draft an Activity/House Change Email (Always Draft, Never Auto-Send)
```bash
python3 poconos_2027/run_cli.py propose-change \
  --proposed-by "<email>" --summary "<summary>" \
  --write-html poconos_2027/output/activity_draft.html
gmail mutate create-draft \
  --to "dambroise89@gmail.com,uthman.adamoh@gmail.com,eddy.gilbert.jr@gmail.com,Eecolon1128@gmail.com,cmorehowardu@gmail.com" \
  --subject "[Poconos 2027] Proposed Update: <short title>" \
  --html --body-file poconos_2027/output/activity_draft.html
```
