# Disaster recovery & business continuity plan

For the billing software of **Clarion Departmentals**. Plain language, so anyone in the shop can follow it.

## 1. What is protected, and how

| Copy | Where | How often | Protects against |
|---|---|---|---|
| The live data | `data/shop.db` on the shop computer | every change, written to disk at once | power cuts (nothing is half-saved) |
| Safety snapshots | `data/snapshots/` | after **every** change (last 200 kept) | a wrong entry, a wrong edit, a bad restore |
| Daily backups | `data/backups/` | once a day (last 90 days kept) | a mistake noticed days later |
| **Cloud copy** | your Google Drive / Dropbox / OneDrive / chosen folder | **within seconds of every change**, retried automatically if the internet is off | theft, fire, a dead disk, a dead computer |
| One copy per day in the cloud | `daily/` in the cloud folder | every day | the cloud copy being overwritten by a mistake |
| Saved bill copies and shop details | `bill_copies/` and `latest/config.json` in the cloud | with every change | rebuilding on a new computer |
| A file you download yourself | pen drive (Backup & restore → Download backup) | monthly (see the checklist) | the cloud account being locked or lost |

The software **never deletes anything in the cloud**. The cloud holds only your billing data, a few MB a year.

**What to expect**

* **Data you could lose if the computer died right now:** with internet, about a minute of work at most. Without internet, the changes made since it went off (they are kept on the computer, and sent automatically as soon as the internet is back).
* **Time to get working again:** same computer, about 5 minutes. A new computer, about an hour.

## 2. One-time set-up

1. In the project folder run `sh setup-cloud-backup.sh` and answer the questions (Google Drive is option 1).
2. A browser window opens. Sign in and press **Allow**. The script then tests the connection and sends the first backup.
3. Open the software. The badge at the top right should say **Backed up** in green. Open the same Google Drive in a browser: you will find a folder **ClarionBilling** with `latest`, `daily` and `bill_copies` inside.
4. Use an account with **2-step verification** switched on. The backup holds customer names, addresses and your GSTIN.

You can also choose or change the place later in **Backup & restore → Change settings**.

## 3. The badge at the top right

| Badge | Meaning | What to do |
|---|---|---|
| ☁ Backed up (time) – green | the cloud has everything | nothing |
| ☁ Backing up… – amber | being sent | wait a minute |
| ☁ No internet · 3 waiting – amber | the cloud cannot be reached. Your work is safe on the computer and goes to the cloud **by itself** when the internet is back | keep working; check again later |
| ☁ Backup problem – red | something needs attention (the message in Backup & restore says what, e.g. the Google sign-in expired) | open Backup & restore and read it; to sign in again run `rclone config reconnect clarion-gdrive:` |
| ☁ Check cloud backup – red | the cloud already holds **more bills** than this computer. Nothing was sent, on purpose, so a new or empty computer can never wipe the good copy | see "New computer" below |
| ☁ Set up cloud backup – red | cloud backup is switched off | do section 2 |

If the badge has not been green for more than a day, treat it as an emergency and fix it that day.

## 4. Routine

* **Every day:** glance at the badge. Green is fine.
* **Every month (5 minutes):** Backup & restore → *Download backup now*, and keep the file on a pen drive kept away from the shop computer. Also open the cloud folder in a browser and check `latest/shop.db` has today's or yesterday's date.
* **Every 3 months (10 minutes), the restore drill:** do a restore from the cloud on a **different** computer or in a test folder, and check the bills are there. A backup that was never tested is only a hope.
* **Once a year:** check the free storage is not full and that you still can sign in to the cloud account.

## 5. If something goes wrong

### A. A wrong entry or bill
Usually no restore is needed: cancel the bill and make the correct one. If many entries are wrong, use B.

### B. Go back to an earlier state (the software still opens)
1. Open **Backup & restore**.
2. Choose where to restore from: a file, an automatic backup on this computer (after-every-change or end-of-day), or the cloud.
3. Press **Check**. You see how many bills are in the backup and how many you have now, and a warning if newer bills would be lost.
4. Press **Restore now**. Your current data is saved first in `data/before_restore/` (and also copied to the cloud), so even a restore can be undone.

### C. The software will not start, or says the database is damaged
1. Close the software. Open a terminal in the project folder.
2. Keep the damaged file: `mv data/shop.db data/shop-DAMAGED.db`
3. Bring back the newest cloud copy: `venv/bin/python cloud_sync.py get latest/shop.db data/shop.db`
   *(no internet: take the newest file in `data/snapshots/`, copy it to `data/shop.db`)*
4. Start the software and check the bills.

### D. The computer is lost, stolen or dead (New computer)
1. Install the software on the new computer (copy `config.example.json` to `config.json`), run `sh start.sh` once, and close it.
2. Run `sh setup-cloud-backup.sh` and choose the **same** cloud account. At the end it may say the cloud already holds more bills. This is correct and protects your data.
3. Bring back the shop details: `venv/bin/python cloud_sync.py get latest/config.json config.json`
4. Start the software → **Backup & restore → Look in the cloud** → choose *Newest copy* → **Check** → **Restore now**.
5. Check the bills and the latest bill number. The badge goes green by itself.
6. Saved bill copies are in the cloud folder `bill_copies`. Download them from the cloud drive in a browser if you need the old printouts. Any bill can also be printed again from the software.

### E. The internet is off for a long time
Keep billing as usual. Everything is saved on the computer. The badge shows how many changes are waiting, and they go up on their own afterwards. If the computer dies while the internet is off, you can lose only the changes made since the internet went off, so if the outage is long, also download a backup to a pen drive (Backup & restore → Download backup now).

### F. The cloud account is locked or the free storage is full
Billing is not affected. Fix the account, or choose another place in **Backup & restore → Change settings**. The full copy is sent again to the new place. Meanwhile keep the monthly pen-drive copies.

## 6. Business continuity: keeping the shop selling while the system is down

* **Keep a paper bill book** (numbered, with carbon copies) as a standby. If the computer is down, write bills by hand.
* When the system is back, enter those bills as **Order bill** with your own invoice number such as `M-1`, `M-2`. They never disturb the automatic number series, and the paper bill and the system bill carry the same number.
* **A second computer** can run the software. Install it, connect the same cloud account (section 5D) and restore from the cloud. **Do not use two computers for billing at the same time**: each has its own data and they do not merge.
* Keep one **pen-drive backup** and a **printed copy of this page** in the shop, and the cloud account's sign-in recovery details in a safe place (not on the shop computer).
* If the shop printer fails, **Download PDF** in the Bills tab makes each bill (or a whole month) as a PDF that can be printed anywhere.

## 7. Good to know

* The first full backup of a new set-up takes a minute. After that, each change sends the database file again (a few hundred KB), so it uses very little internet.
* The software checks the database for damage before every send. A damaged database is **never** sent: the last good cloud copy is kept and the badge turns red.
* The backup program for Google Drive and similar services is **rclone**, a free and widely used tool. The software asks it only to copy files; it never deletes.
* The free offers of cloud services can change. Look at your cloud account once a year.
