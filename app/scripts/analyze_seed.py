import os
import re
from datetime import datetime, date

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
seed_path = os.environ.get("SEED_SQL_PATH") or os.path.join(BASE_DIR, "..", "seed", "seed.sql")

VALID_BLOCKS = {"Sonari", "Rajapara", "Dhemaji Pathar", "Borgaon", "Namti", "Khelua"}
TODAY = date(2026, 10, 7)

total_rows = 0
in_copy = False

pending_older_15d = 0
under_60 = 0
missing_doc = 0
outside_blocks = set()
outside_blocks_count = 0
mobile_counts = {}
bank_counts = {}
statuses = {}
decided_by_set = set()

with open(seed_path, "r", encoding="utf-8", errors="ignore") as f:
    for line in f:
        if line.startswith("COPY applications "):
            in_copy = True
            continue
        if in_copy:
            if line.startswith(r"\."):
                break
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) < 18:
                continue
            total_rows += 1
            
            app_id, app_no, name, mobile, dob_str, gender, m_status, h_name, h_emp, village, block, bank, ifsc, doc_path, status, submitted_at_str, decided_at_str, decided_by = parts[:18]
            
            # Status count
            statuses[status] = statuses.get(status, 0) + 1
            
            # Decided by
            if decided_by:
                decided_by_set.add(decided_by)
                
            # Mobile count
            mobile_counts[mobile] = mobile_counts.get(mobile, 0) + 1
            
            # Bank count
            if bank:
                bank_counts[bank] = bank_counts.get(bank, 0) + 1
                
            # Missing doc_path
            if not doc_path:
                missing_doc += 1
                
            # Block outside BLOCKS
            if block not in VALID_BLOCKS:
                outside_blocks.add(block)
                outside_blocks_count += 1
                
            # DOB age check on TODAY (2026-10-07)
            if dob_str:
                try:
                    dob = datetime.strptime(dob_str, "%Y-%m-%d").date()
                    age = TODAY.year - dob.year - ((TODAY.month, TODAY.day) < (dob.month, dob.day))
                    if age < 60:
                        under_60 += 1
                except Exception:
                    pass
                    
            # Pending > 15 days
            if status == "PENDING" and submitted_at_str:
                try:
                    sub_dt = datetime.strptime(submitted_at_str, "%Y-%m-%d %H:%M:%S")
                    if (datetime(2026, 10, 7) - sub_dt).days > 15:
                        pending_older_15d += 1
                except Exception:
                    pass

dup_mobiles = {k: v for k, v in mobile_counts.items() if v > 1}
dup_banks = {k: v for k, v in bank_counts.items() if v > 1}

print(f"Total rows: {total_rows}")
print(f"Statuses: {statuses}")
print(f"Decided by set: {decided_by_set}")
print(f"Pending older than 15 days: {pending_older_15d}")
print(f"Under 60 DOBs (as of 2026-10-07): {under_60}")
print(f"Missing doc_path: {missing_doc}")
print(f"Outside valid BLOCKS count: {outside_blocks_count}, unique: {outside_blocks}")
print(f"Duplicate mobiles count: {len(dup_mobiles)}")
print(f"Duplicate banks count: {len(dup_banks)}")
