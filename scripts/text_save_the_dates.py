#!/usr/bin/env python3
"""Text every household in save-the-date-links.csv from this Mac's Messages app.

Nothing is sent unless you pass --send (or --test-to). Typical order:

    python3 scripts/text_save_the_dates.py                          # preview, sends nothing
    python3 scripts/text_save_the_dates.py --test-to +1XXXXXXXXXX   # one sample, to yourself
    python3 scripts/text_save_the_dates.py --send --limit 3         # a small first batch
    python3 scripts/text_save_the_dates.py --send                   # everyone not yet texted
    python3 scripts/text_save_the_dates.py --check                  # what was actually delivered

For someone without iMessage, once --check shows it failed (needs Text Message Forwarding on the iPhone):

    python3 scripts/text_save_the_dates.py --send --service sms --resend --only "Household Name"

Every attempt is recorded in save-the-date-text-log.csv, and a household in that log is not texted again.
The first send makes macOS ask whether your terminal may control Messages. --check reads the Messages
database, so your terminal needs Full Disk Access (System Settings > Privacy & Security).
"""

import argparse
import csv
import random
import re
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "save-the-date-links.csv"
LOG_PATH = ROOT / "save-the-date-text-log.csv"
CHAT_DB = Path.home() / "Library/Messages/chat.db"
LOG_FIELDS = ("time", "household", "phone", "link", "service", "status", "detail")

US_PHONE = re.compile(r"\+1[2-9]\d{2}[2-9]\d{6}")
APPLE_EPOCH = 978307200  # 2001-01-01 UTC, the zero point of chat.db timestamps

# Phone and message arrive as arguments, so nothing in the CSV is ever interpreted as AppleScript.
APPLESCRIPT = """
on run {phoneNumber, messageText, serviceName}
    tell application "Messages"
        if serviceName is "sms" then
            set acct to first account whose service type is SMS and enabled is true
        else
            set acct to first account whose service type is iMessage and enabled is true
        end if
        send messageText to participant phoneNumber of acct
    end tell
end run
"""


class SendFailed(Exception):
    """Messages refused the text, so it did not go out."""


class SendUncertain(Exception):
    """Messages never answered, so the text may or may not have gone out."""


def send_text(phone, message, service):
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-", phone, message, service],
            input=APPLESCRIPT,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        raise SendUncertain("osascript timed out") from exc
    if result.returncode:
        error = result.stderr.strip()
        if "-1712" in error:  # AppleEvent timed out
            raise SendUncertain(error)
        raise SendFailed(error)


def read_households():
    with CSV_PATH.open(newline="", encoding="utf-8-sig") as f:
        return [{key: (value or "").strip() for key, value in row.items() if key} for row in csv.DictReader(f)]


def read_log():
    """The latest log entry per household, keyed by its link (unique, unlike names and phones)."""
    if not LOG_PATH.exists():
        return {}
    with LOG_PATH.open(newline="", encoding="utf-8") as f:
        return {row["link"]: row for row in csv.DictReader(f)}


def write_log(household, service, status, detail=""):
    is_new = not LOG_PATH.exists()
    with LOG_PATH.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, LOG_FIELDS)
        if is_new:
            writer.writeheader()
        writer.writerow(
            {
                "time": datetime.now().astimezone().isoformat(timespec="seconds"),
                "household": household["household"],
                "phone": household["phone"],
                "link": household["link"],
                "service": service,
                "status": status,
                "detail": detail,
            }
        )


def plan(households, log, args):
    """Split households into those to text and (household, reason) pairs to skip."""
    phone_counts = Counter(h["phone"] for h in households if h["phone"])
    ready, skipped = [], []
    for h in households:
        if args.only and h["household"] not in args.only:
            continue
        previous = log.get(h["link"])
        if not h["phone"]:
            reason = "no phone number"
        elif not US_PHONE.fullmatch(h["phone"]):
            reason = f"invalid phone number {h['phone']}"
        elif phone_counts[h["phone"]] > 1 and not args.allow_shared:
            reason = f"{h['phone']} is listed for more than one household"
        elif not h["link"] or h["link"] not in h["message"]:
            reason = "message does not contain the household's link"
        elif previous and previous["status"] == "sent" and not args.resend:
            reason = f"already sent {previous['time']}"
        elif previous and previous["status"] == "attempting" and not args.resend:
            reason = "an earlier attempt has no recorded outcome; look in Messages, then use --resend --only if needed"
        else:
            ready.append(h)
            continue
        skipped.append((h, reason))
    return ready[: args.limit], skipped


def send_all(ready, args):
    answer = input(f"\nThis texts {len(ready)} household(s) for real. Type 'send {len(ready)}' to go ahead: ")
    if answer.strip() != f"send {len(ready)}":
        sys.exit("Nothing sent.")

    sent = 0
    for number, h in enumerate(ready, start=1):
        if number > 1:
            time.sleep(random.uniform(args.delay, args.delay * 2))
        # Logged before sending: if this is interrupted, a rerun won't text the household twice.
        write_log(h, args.service, "attempting")
        try:
            send_text(h["phone"], h["message"], args.service)
        except SendFailed as exc:
            write_log(h, args.service, "failed", str(exc))
            sys.exit(f"Stopped after {sent} sent: {h['household']} failed: {exc}\nFix that, then rerun to continue.")
        except SendUncertain as exc:
            sys.exit(
                f"Stopped after {sent} sent: no answer for {h['household']} ({exc}).\n"
                "Look in Messages to see whether it went out. Rerunning skips this household."
            )
        write_log(h, args.service, "sent")
        sent += 1
        print(f"[{number}/{len(ready)}] handed to Messages: {h['household']}")
    print(f"\n{sent} handed to Messages. Wait a few minutes, then run with --check to see what was delivered.")


def check(log):
    """Report what Messages recorded for each text in the log."""
    try:
        db = sqlite3.connect(f"{CHAT_DB.as_uri()}?mode=ro", uri=True)
        db.execute("SELECT 1 FROM message LIMIT 1")
    except sqlite3.Error as exc:
        sys.exit(f"Can't read the Messages database ({exc}). Give your terminal Full Disk Access and reopen it.")

    for entry in log.values():
        if entry["status"] == "failed":
            print(f"FAILED         {entry['household']}: {entry['detail']}")
            continue
        logged_at = datetime.fromisoformat(entry["time"]).timestamp()
        # The first outgoing message to this number from about when we sent. "sent" is logged just after the send.
        row = db.execute(
            """
            SELECT message.service, message.error, message.is_delivered, message.is_sent
            FROM message JOIN handle ON handle.ROWID = message.handle_id
            WHERE handle.id = ? AND message.is_from_me = 1 AND message.date >= ?
            ORDER BY message.date LIMIT 1
            """,
            (entry["phone"], int((logged_at - 65 - APPLE_EPOCH) * 1_000_000_000)),
        ).fetchone()
        if row is None:
            result = "NOT FOUND"
        else:
            service, error, delivered, was_sent = row
            if error:
                result = f"FAILED ({error})"
            elif delivered:
                result = "delivered"
            elif was_sent and service != "iMessage":
                result = f"sent as {service}"  # SMS gives no delivery receipt
            else:
                result = "NOT DELIVERED"
        print(f"{result:<14} {entry['household']} {entry['phone']}")
    db.close()


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--send", action="store_true", help="really send (asks for confirmation first)")
    mode.add_argument("--test-to", metavar="PHONE", help="send one sample message to this number; not logged")
    mode.add_argument("--check", action="store_true", help="show delivery status of texts already sent")
    parser.add_argument("--only", action="append", metavar="HOUSEHOLD", help="exact household name; repeatable")
    parser.add_argument("--limit", type=int, help="text at most this many households")
    parser.add_argument("--service", choices=("imessage", "sms"), default="imessage")
    parser.add_argument("--delay", type=float, default=8, help="minimum seconds between texts (default 8)")
    parser.add_argument("--resend", action="store_true", help="text again despite the log; requires --only")
    parser.add_argument("--allow-shared", action="store_true", help="allow a number listed for several households")
    args = parser.parse_args()
    if args.resend and not args.only:
        parser.error("--resend requires --only")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.delay < 0:
        parser.error("--delay can't be negative")
    if args.test_to and not US_PHONE.fullmatch(args.test_to):
        parser.error("--test-to must look like +1XXXXXXXXXX")
    return args


def main():
    args = parse_args()
    log = read_log()
    if args.check:
        check(log)
        return

    households = read_households()
    unknown = set(args.only or ()) - {h["household"] for h in households}
    if unknown:
        sys.exit(f"Not in the CSV: {', '.join(sorted(unknown))}")

    if args.test_to:
        sample = next((h for h in households if not args.only or h["household"] in args.only), None)
        if sample is None:
            sys.exit("The CSV is empty.")
        try:
            send_text(args.test_to, sample["message"], args.service)
        except (SendFailed, SendUncertain) as exc:
            sys.exit(f"Test failed: {exc}")
        print(f"Handed {sample['household']}'s message to Messages for {args.test_to}.")
        return

    ready, skipped = plan(households, log, args)
    for h in ready:
        print(f"{h['household']} ({h['phone']})\n    {h['message']}")
    if skipped:
        print("\nSkipping:")
        for h, reason in skipped:
            print(f"  {h['household']}: {reason}")
    print(f"\n{len(ready)} to text by {args.service}, {len(skipped)} skipped.")

    if not args.send:
        print("Preview only, nothing sent. Add --send to text them.")
    elif ready:
        send_all(ready, args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nInterrupted. Rerun to continue; anyone already attempted is skipped.")
