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

Full plan (what to do if the computer dies, the internet is off, etc.): **[DISASTER_RECOVERY.md](DISASTER_RECOVERY.md)**.

- **Every change is saved to disk immediately**, and a full copy of the database is kept in `data/snapshots/` after each change (the last 200 are kept).
- **Daily backups** are kept in `data/backups/` (last 90 days). Bill copies are in `data/bill_copies/`. Copies of deleted cancelled bills are in `data/deleted_copies/`.
- **Automatic cloud backup:** run `sh setup-cloud-backup.sh` once (Google Drive, Dropbox, OneDrive, or any folder). After that every change is copied to the cloud within seconds. If the internet is off, the software keeps working and sends everything by itself when the internet is back. The badge at the top right shows the state (green = everything is in the cloud).
- **Backup & restore** (top right): download a backup file, check the cloud connection, and **restore** from a file, from this computer's automatic backups, or from the cloud. A restore first saves your current data in `data/before_restore/`, so it can be undone.
- **Never copy `data/shop.db` by hand while the software is running.** Use the backup screen or the backup script.

### If something goes wrong (restore)
Open **Backup & restore** and use the restore section. If the software will not even start, see section 5C of `DISASTER_RECOVERY.md`.
