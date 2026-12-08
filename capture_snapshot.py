"""Capture today's Element CSV without editing or copying the source.
Python 3.10+, standard library only. Run within your institution's approved
storage environment. Snapshots are confidential pseudonymized data.
"""
import csv
import hashlib
import hmac
import io
import json
import math
import os
from pathlib import Path
import sys
from datetime import date, datetime, timedelta

HERE = Path(__file__).resolve().parent
PREFIX = "accelerated bachelor's"
# First alias is the actual field name in the previous exports.
ALIASES = {
    "id": ("Element ID", "Unnamed: 0", "ElementID"),
    "active": ("Active Major - Calculated", "Active Major"),
    "intended": ("Intended Major",),
    "stage": ("Active Funnel Stage - Calculated", "Active Funnel Stage"),
    "inquiry": ("Date of Inquiry", "Inquiry Date"),
    "start": ("Application Start Date",),
    "submit": ("Application Submitted Date *", "Application Submit Date", "Application Submitted Date"),
    "admit": ("Admitted Date",),
    "deposit": ("Deposited Date",),
    "withdraw": ("Withdrawn Date", "Withdrawal Date"),
    "clicks": ("Total Email Clicks - Calculated", "Total Email Clicks"),
    "last_click": ("Date of Last Email Click - Calculated", "Date of Last Email Click"),
    "term": ("Intended Term",),
}
REQUIRED = ("id", "active", "start", "submit", "admit", "deposit", "clicks", "last_click")
VERIFY = ("stage", "intended", "withdraw", "inquiry")
FEATURES = ("log_inquiry_age", "inquiry_missing", "log_click_age", "click_missing",
            "log_clicks", "click_count_missing")
SNAP_COLS = ["key", "as_of", "eligible", "eligibility_verified", "start", "bad_label",
             *FEATURES, "click_count", "rule", "clicks_7d", "clicks_14d", "clicks_30d"]
QUEUE_COLS = ["rank", "element_id", "as_of", "intended_term", "intent_tier", "reason",
              "days_since_click", "days_since_inquiry", "total_clicks", "clicks_7d",
              "clicks_14d", "clicks_30d", "status"]
NULLS = {"", "na", "n/a", "null", "none"}
POST_STAGE = {"APPLICATION_START", "APPLICATION_SUBMIT", "ADMIT", "CONDITIONAL_ADMIT", "DEPOSIT", "ENROLL", "DENIED", "WITHDRAWN"}
def clean(value):
    value = (value or "").strip()
    return "" if value.casefold() in NULLS else value

def parse_date(value):
    value = clean(value)
    if not value:
        return None
    try:
        # ISO timestamp with explicit offset is converted to the computer's timezone.
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (stamp.astimezone() if stamp.tzinfo else stamp).date()
    except ValueError:
        for fmt in ("%m/%d/%Y", "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S",
                    "%m/%d/%Y %I:%M %p", "%m/%d/%Y %I:%M:%S %p"):
            try:
                return datetime.strptime(value, fmt).date()
            except ValueError:
                pass
    raise ValueError("An export date could not be parsed. Check CSV date format; no snapshot written.")

def parse_count(value):
    value = clean(value)
    if not value:
        return None
    try:
        n = float(value.replace(",", ""))
        if not math.isfinite(n) or n < 0 or not n.is_integer():
            raise ValueError
        return int(n)
    except ValueError:
        raise ValueError("Invalid email-click count; no snapshot written.") from None

def fresh_read(path, today):
    before = path.stat()
    if datetime.fromtimestamp(before.st_mtime).date() != today:
        raise ValueError("Dropbox file modification date is not today. Wait for today's fresh export.")
    raw = path.read_bytes()
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("Dropbox file changed while reading; retry after synchronization.")
    if len(raw) != before.st_size or not raw:
        raise ValueError("Empty or incomplete export.")
    return raw

def read_source(raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    if not reader.fieldnames:
        raise ValueError("CSV has no header.")
    fields = [h.strip() for h in reader.fieldnames]
    if len(fields) != len(set(fields)):
        raise ValueError("Duplicate CSV headers.")
    reader.fieldnames = fields
    mapping = {key: next((alias for alias in aliases if alias in fields), None)
               for key, aliases in ALIASES.items()}
    missing = [ALIASES[k][0] for k in REQUIRED if not mapping[k]]
    if missing:
        raise ValueError("Required export fields missing: " + ", ".join(missing))
    rows, ids = [], set()
    for row in reader:
        if None in row or any(v is None for v in row.values()):
            raise ValueError("Malformed CSV row; wait for complete export.")
        def get(key):
            return clean(row[mapping[key]]) if mapping[key] else ""
        id_ = get("id")
        if not id_ or id_ in ids:
            raise ValueError("Missing or duplicate Element ID; no snapshot written.")
        ids.add(id_)
        rows.append({key: get(key) for key in ALIASES})
    if not rows:
        raise ValueError("CSV contains no records.")
    return rows, [k for k in VERIFY if not mapping[k]]

def key_for(id_, secret):
    return hmac.new(secret, id_.encode("utf-8"), hashlib.sha256).hexdigest()

def flag(value):
    return "TRUE" if value else "FALSE"

def read_history(archive, today):
    history = {}
    tracked = set()
    for path in sorted(archive.glob("snapshot_????-??-??.csv")):
        day = date.fromisoformat(path.stem.removeprefix("snapshot_"))
        with path.open(encoding="utf-8", newline="") as f:
            keys = {}
            for r in csv.DictReader(f):
                if r["as_of"] != day.isoformat() or r["key"] in keys:
                    raise ValueError("Invalid or duplicate IDs in archived snapshot.")
                keys[r["key"]] = {"click_count": r["click_count"]}
        if not keys:
            raise ValueError("Empty archived snapshot.")
        tracked.update(keys)
        if day >= today - timedelta(days=30):
            history[day] = keys
    return history, tracked

def click_delta(key, today, clicks, days, history):
    """Exact endpoint difference; no imputation and no known counter resets."""
    earlier = today - timedelta(days=days)
    baseline = history.get(earlier, {}).get(key, {}).get("click_count", "")
    if clicks is None or baseline == "":
        return ""
    previous = int(baseline)
    for d in sorted(history):
        if earlier < d < today:
            current = history[d].get(key, {}).get("click_count", "")
            if current == "":
                # Gaps are not proof of no activity or no counter reset.
                continue
            current = int(current)
            if current < previous:
                return ""
            previous = current
    return clicks - int(baseline) if clicks >= previous else ""

def process(rows, missing_verify, history, today, secret, tracked):
    snapshot, queue = [], []
    for row in rows:
        key = key_for(row["id"], secret)
        active = row["active"].casefold().startswith(PREFIX)
        intended = row["intended"].casefold().startswith(PREFIX)
        if not (active or intended or key in tracked):
            continue
        dates = {k: parse_date(row[k]) for k in ("inquiry", "start", "submit", "admit", "deposit", "withdraw", "last_click")}
        if any(d and d > today for d in dates.values()):
            raise ValueError("Future event dates relative to capture; check export dates.")
        clicks = parse_count(row["clicks"])
        stage = row["stage"].upper()
        downstream = any(dates[k] for k in ("submit", "admit", "deposit"))
        bad_label = dates["start"] is None and (downstream or stage in POST_STAGE - {"WITHDRAWN"})
        # Provisional queue allowed with active major and no observed conversion,
        # but no training anchor unless full eligibility fields are available.
        scope = active and ("intended" in missing_verify or intended)
        eligible = (scope and ("stage" in missing_verify or stage == "PROSPECT")
                    and not any(dates[k] for k in ("start", "submit", "admit", "deposit", "withdraw")))
        verified = eligible and not missing_verify
        ca = (today - dates["last_click"]).days if dates["last_click"] else None
        ia = (today - dates["inquiry"]).days if dates["inquiry"] else None
        tier = (3 if ca is not None and ca <= 14 else
                2 if ca is not None and ca <= 30 and clicks is not None and clicks >= 3 else
                1 if ia is not None and ia <= 14 else 0)
        reason = ("No recent observed intent signal", "Inquiry within 14 days",
                  "At least 3 clicks; last within 30 days", "Email click within 14 days")[tier]
        deltas = {f"clicks_{n}d": click_delta(key, today, clicks, n, history) for n in (7, 14, 30)}
        snapshot.append({
            "key": key, "as_of": today.isoformat(), "eligible": flag(eligible),
            "eligibility_verified": flag(verified), "start": dates["start"] or "", "bad_label": flag(bad_label),
            "log_inquiry_age": math.log1p(ia or 0), "inquiry_missing": int(ia is None),
            "log_click_age": math.log1p(ca or 0), "click_missing": int(ca is None),
            "log_clicks": math.log1p(clicks or 0), "click_count_missing": int(clicks is None),
            "click_count": clicks if clicks is not None else "", "rule": tier, **deltas
        })
        if eligible:
            queue.append({"element_id": row["id"], "as_of": today.isoformat(),
                          "intended_term": row["term"], "intent_tier": tier, "reason": reason,
                          "days_since_click": ca if ca is not None else "",
                          "days_since_inquiry": ia if ia is not None else "",
                          "total_clicks": clicks if clicks is not None else "", **deltas,
                          "status": ("Verify contact permission and CRM status" if verified else
                                     "PROVISIONAL: verify prospect stage, withdrawal, program and consent"),
                          "_key": key})
    if not snapshot:
        raise ValueError("No accelerated or previously tracked records; check export scope.")
    current_keys = {r["key"] for r in snapshot}
    if history:
        recent = set(history[max(history)])
        overlap = len(current_keys & recent) / len(recent)
        if overlap < .80:
            raise ValueError("More than 20% of previous IDs absent; audit export scope or hash key.")
    queue.sort(key=lambda r: (-r["intent_tier"], r["days_since_click"] == "",
                             r["days_since_click"] or 0, r["days_since_inquiry"] == "",
                             r["days_since_inquiry"] or 0, r["_key"]))
    for i, row in enumerate(queue, 1):
        row["rank"] = i
        del row["_key"]
    return snapshot, queue

def write_new_csv(path, columns, rows):
    # Prepare completely, then exclusive creation: no overwrite of archived data.
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    with path.open("x", encoding="utf-8", newline="") as f:
        f.write(buf.getvalue())

def capture(config_path=HERE / "config.json"):
    config = json.loads(config_path.read_text(encoding="utf-8"))
    source = Path(config["source_csv"]).expanduser()
    private = Path(config["private_data_dir"]).expanduser()
    today = date.today() # Windows computer should be set to Eastern time.
    archive = private / "snapshots"
    results = private / "results"
    archive.mkdir(parents=True, exist_ok=True)
    results.mkdir(parents=True, exist_ok=True)
    path = archive / f"snapshot_{today}.csv"
    queue_path = results / f"INTERNAL_queue_{today}.csv"
    if path.exists() or queue_path.exists():
        print("Today's snapshot/queue already exists. No files overwritten.")
        return False
    secret = (private / "hash_key.txt").read_bytes().strip()
    if len(secret) < 32:
        raise ValueError("Missing/invalid stable private hash key. Do not regenerate it after capture.")
    raw = fresh_read(source, today)
    rows, missing = read_source(raw)
    history, tracked = read_history(archive, today)
    if history and max(history) >= today:
        raise ValueError("Archive contains today/future dates; audit local clock.")
    snapshots, queue = process(rows, missing, history, today, secret, tracked)
    # Archive is the primary deliverable. Outputs are exclusive and local.
    write_new_csv(path, SNAP_COLS, snapshots)
    write_new_csv(queue_path, QUEUE_COLS, queue)
    print(f"Captured {len(snapshots)} tracked records; outreach review queue: {len(queue)}.")
    print(f"Snapshot: {path}\nQueue: {queue_path}")
    if missing:
        print("Training eligibility not verified. Add fields: " + ", ".join(ALIASES[k][0] for k in missing))
    print("Observed-intent rules only, NOT model probabilities. Verify CRM status and contact permission.")
    return True

if __name__ == "__main__":
    try:
        capture()
    except (OSError, ValueError, csv.Error, UnicodeError, KeyError) as exc:
        print(f"Capture stopped: {exc}", file=sys.stderr)
        sys.exit(1)
