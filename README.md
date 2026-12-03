# Shop Billing

Local-only billing + basic accounting for a small shop. Prints A5 "Bill of Supply" copies, keeps a permanent copy of every bill, tracks payments (cash / UPI / card / cheque / NEFT, split allowed), expenses, customer dues, and exports month-end Excel for the CA.

## Setup (new computer)
1. Install Python 3.
2. Copy `config.example.json` to `config.json` and fill in the shop details.
3. Run `start.bat` (Windows) or `./start.sh` (Mac/Linux). The browser opens at http://127.0.0.1:5000.

## Printing
Use the print dialog: paper A5, scale 100%, margins None, headers/footers off.

## Your data
Everything is stored in `data/` (`shop.db`, `bill_copies/`, `backups/`) and is **not** part of the repo.
Back that folder up weekly (pen drive / cloud drive). To move to another PC, copy `data/` and `config.json` across.
Do not run the software on two PCs expecting the bills to sync - each PC has its own data.


## Keeping the data safe

- **Every change is saved to disk immediately**, and a full copy of the database is kept in `data/snapshots/` after each change (the last 200 are kept).
- **Daily backups** are kept in `data/backups/` (last 90 days). Bill copies are in `data/bill_copies/`. Copies of deleted cancelled bills are in `data/deleted_copies/`.
- **Copy the data off the computer** at least once a week with `backup-now.sh` (Linux) or `backup-now.bat` (Windows), pointing it at a pen drive or a Google Drive / OneDrive folder. A copy on the same computer does not protect against a dead disk.
- **Never copy `data/shop.db` by hand while the software is running.** Use the backup script or the "Download backup" link.

### If something goes wrong (restore)
1. Stop the software (Ctrl+C in its terminal, or restart the computer).
2. In `data/snapshots/`, pick the newest file before the problem (names look like `shop-20261201-183000-123456.db`).
3. Rename a copy of it to `shop.db` and place it in `data/`, replacing the old file. Keep the old file, just in case.
4. Start the software again and check the bills and purchases.
