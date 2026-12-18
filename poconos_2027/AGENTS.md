# Poconos 2027 Trip Agent — Rules (Keep Short to Minimize Tokens)

- **Deterministic first:** Use `python3 poconos_2027/run_cli.py` and `python3 poconos_2027/sync_all.py` for all math, balance recalculations, Excel generation, and HTML rendering. Do not compute splits by hand or invoke LLMs for arithmetic.
- **Email guardrails:**
  - Quarterly payment reminders (Mar 1, Jun 1, Sep 1, Nov 1, 2027) may auto-send (and always include the "Who Paid So Far" ledger).
  - Activity, house, or itinerary changes must **NEVER** auto-send — always save a Gmail draft for organizer approval (`cmorehowardu@gmail.com`).
  - Use `--html --body-file` with inline CSS for Gmail tables.
- **Live Google Site embed:** Sync updates in-place to Google Sheet ID `1ygHuFeIt-O0NNl81F4pz1nvRzEy_yOL171z7eEYg5Hg` (`python3 poconos_2027/sync_all.py --push-sheet`). Never create duplicate Sheets or widen Drive sharing without explicit organizer confirmation.
- **Participants (5 emails / 3 families):**
  - `dambroise` (6 guests): `dambroise89@gmail.com`
  - `adamoh_faniyan` (4 guests): `cmorehowardu@gmail.com`, `uthman.adamoh@gmail.com`
  - `gilbert_colon` (4 guests): `eddy.gilbert.jr@gmail.com`, `Eecolon1128@gmail.com`
- **Security:** Never commit `.env*`, tokens, or `poconos_2027/output/`. Run `python3 -m unittest discover -s tests -v` before committing changes.
