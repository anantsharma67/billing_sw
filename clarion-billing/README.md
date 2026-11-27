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
