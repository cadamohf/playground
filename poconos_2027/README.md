# Three Families, One Roof: 2027 Poconos Winter Trip Agent

Automated deposit tracker, Excel (`.xlsx`) ledger generator, dynamic house & excursion cost calculator, quarterly payment reminder engine, and Gemini-powered email/itinerary coordinator for the **Dec 16 – Dec 21, 2027** Poconos winter trip.

## Current Baseline (House TBD + Starter Deposits Logged)

- **Collected so far:** **\$450** (\$150 starter deposit paid by each of the 3 families)
- **House status:** TBD placeholder estimate (\$3,843 split equally = \$1,281/family). Once the group chooses a cabin, running `set-house` recalculates every family's remaining unpaid installments automatically.
- **Excursion tickets:** Aquatopia Monday Discount (\$40/person = \$560) is included; optional excursions (Snow Tubing, Skiing, Winery Flights) stay unbilled until the group decides and approves them.

| Family | Size | Emails | Est. Share | Paid So Far | Remaining | Quarterly (Mar 1, Jun 1, Sep 1, Nov 1, 2027) |
| :--- | :---: | :--- | :---: | :---: | :---: | :--- |
| **Dambroise Family** | 6 | `dambroise89@gmail.com` | \$2,706 | \$150 | \$2,556 | \$639 × 4 |
| **Adamoh-Faniyan Family** | 4 | `cmorehowardu@gmail.com`, `uthman.adamoh@gmail.com` | \$2,231 | \$150 | \$2,081 | \$520 × 3 + \$521 |
| **Gilbert / Colon Family** | 4 | `eddy.gilbert.jr@gmail.com`, `Eecolon1128@gmail.com` | \$2,231 | \$150 | \$2,081 | \$520 × 3 + \$521 |

## Autonomy Policy
- **Payment Reminders:** Auto-send on due-date windows (14 days before, 3 days before, due date, and 2/7 days overdue if unpaid), including a **"Group Deposit Ledger — Who Paid So Far"** table so everyone sees who has paid.
- **Activity Changes:** Always create a **Gmail Draft** for organizer approval (`cmorehowardu@gmail.com`) before broadcasting to the group.
- **Deposit Tracking:** Uses `gemini-4-hydrogen` (via `google-genai` Interactions API) to classify incoming participant emails and log deposits idempotently.

## Local CLI Commands

```bash
cd poconos_2027
python3 run_cli.py status
python3 run_cli.py export-excel
python3 run_cli.py render-dashboard
python3 run_cli.py render-group-reminder
python3 run_cli.py check-reminders --date 2027-02-15 --write-html-dir output/reminders
python3 run_cli.py record-deposit --family dambroise --amount 639 --method Zelle
python3 run_cli.py set-house --name "Pocono Pines Lodge" --total-cost 4200 --status confirmed
python3 run_cli.py set-excursion-status --item-id camelback_snow_tubing --status approved --unit-cost 45
python3 run_cli.py add-excursion --name "Kalahari Day Pass" --split-method per_person --unit-cost 65 --status approved
```

## Running Tests

```bash
cd poconos_2027
python3 -m unittest discover -s tests -v
```

## Deploying to Cloud Run Later (Optional)
This service is Cloud Run-ready via `Dockerfile` + `src/app.py` (`/health`, `/status`, `/dashboard`, `POST /cron/check`) and uses `GEMINI_API_KEY` from Secret Manager (never committed to Git).
