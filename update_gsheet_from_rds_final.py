#!/usr/bin/env python3
"""
update_gsheet_from_rds_final.py

Usage:
  - Ensure GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are exported in your environment.
  - config1.ini must contain sections: [ssh], [database], [query], [google_sheet].
  - Requires: pip install paramiko google-api-python-client google-auth-httplib2 google-auth-oauthlib
"""

import re
import os
import json
import configparser
import paramiko
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import time
start_time = time.time()

# -------------------------
# Utilities
# -------------------------
def wait_for_text(chan, texts, timeout=60):
    """Wait until any of texts appears in the channel output. Return full buffer collected."""
    if isinstance(texts, str):
        texts = (texts,)
    buff = ""
    end = time.time() + timeout
    while time.time() < end:
        if chan.recv_ready():
            chunk = chan.recv(16384).decode(errors="ignore")
            buff += chunk
            for t in texts:
                if t in buff:
                    return buff
        time.sleep(0.12)
    return buff

# -------------------------
# Google Sheets service builder
# -------------------------
def get_sheets_service():
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError("Set environment variables GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET")

    oauth_config = {
        "installed": {
            "client_id": client_id,
            "project_id": "sheet2alias-auto",
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
            "client_secret": client_secret,
            "redirect_uris": ["http://localhost"]
        }
    }

    oauth_file = "google_oauth.json"
    token_file = "token.json"

    # write minimal client config (only for local flow)
    with open(oauth_file, "w") as f:
        json.dump(oauth_config, f)

    SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

    creds = None
    if os.path.exists(token_file):
        creds = Credentials.from_authorized_user_file(token_file, SCOPES)

    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file(oauth_file, SCOPES)
        creds = flow.run_local_server(port=0)
        with open(token_file, "w") as t:
            t.write(creds.to_json())

    return build("sheets", "v4", credentials=creds)

# -------------------------
# Parse MySQL ASCII table (robust & fast)
# -------------------------

def parse_mysql_ascii_table(raw_output):
    """
    Correct MySQL ASCII-table parser.
    Strictly requires:
       separator
       header row
       separator
    Prevents data being taken as header.
    """

    lines = raw_output.splitlines()

    # Remove MySQL continuation prompts ("->")
    cleaned = []
    for ln in lines:
        cleaned_line = re.sub(r'^\s*->\s?', '', ln)
        cleaned.append(cleaned_line.rstrip())

    # Find separator lines
    sep_pattern = r'^\s*\+[+\- ]+\+\s*$'
    sep_inds = [i for i, l in enumerate(cleaned) if re.match(sep_pattern, l)]

    tables = []

    for idx in sep_inds:

        # Need: sep → header → sep
        if idx + 2 >= len(cleaned):
            continue

        header_line = cleaned[idx + 1]
        next_sep = cleaned[idx + 2]

        # Header must contain "|"
        if "|" not in header_line:
            continue

        # The row after header MUST be a separator, otherwise reject
        if not re.match(sep_pattern, next_sep):
            continue

        # Extract header cells
        header_cells = [c.strip() for c in header_line.split("|")[1:-1]]

        # Header must contain at least one alphabetic field name
        if not any(re.search(r"[A-Za-z_]", h) for h in header_cells):
            continue

        # Find data rows until next separator
        j = idx + 3
        while j < len(cleaned) and not re.match(sep_pattern, cleaned[j]):
            j += 1

        data_lines = cleaned[idx + 3:j]
        data_rows = [ln for ln in data_lines if "|" in ln]

        if not data_rows:  # skip empty tables
            continue

        tables.append((header_cells, data_rows))

    # No table found
    if not tables:
        return [], []

    # Choose last detected table
    header_cells, data_lines = tables[-1]

    # Parse data rows
    rows = []
    for row_line in data_lines:
        if "|" not in row_line:
            continue
        parts = [c.strip() for c in row_line.split("|")[1:-1]]
        rows.append(parts)

    return header_cells, rows

# -------------------------
# Google Sheets helpers
# -------------------------
def get_sheet_id_by_name(service, spreadsheet_id, sheet_name):
    meta = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
    for s in meta.get("sheets", []):
        props = s.get("properties", {})
        if props.get("title") == sheet_name:
            return props.get("sheetId")
    return None

def clear_sheet_values(service, spreadsheet_id, sheet_name):
    service.spreadsheets().values().clear(spreadsheetId=spreadsheet_id, range=sheet_name, body={}).execute()

def remove_basic_filter(service, spreadsheet_id, sheet_id):
    try:
        service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests":[{"clearBasicFilter":{"sheetId":sheet_id}}]}).execute()
    except HttpError:
        # ignore if no filter present or any minor error
        pass

def write_values(service, spreadsheet_id, sheet_name, values):
    body = {"values": values}
    service.spreadsheets().values().update(spreadsheetId=spreadsheet_id, range=f"{sheet_name}!A1", valueInputOption="RAW", body=body).execute()

def bold_header(service, spreadsheet_id, sheet_id, num_columns):
    if num_columns <= 0:
        return
    req = {
        "requests": [
            {
                "repeatCell": {
                    "range": {
                        "sheetId": sheet_id,
                        "startRowIndex": 0,
                        "endRowIndex": 1,
                        "startColumnIndex": 0,
                        "endColumnIndex": num_columns
                    },
                    "cell": {
                        "userEnteredFormat": {
                            "textFormat": {"bold": True}
                        }
                    },
                    "fields": "userEnteredFormat.textFormat.bold"
                }
            }
        ]
    }
    service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body=req).execute()

# -------------------------
# Main
# -------------------------
def main():
    cfg = configparser.ConfigParser()
    cfg.read("config.ini")

    # SSH / DB / Query / Sheet config
    ssh_host = cfg["ssh"]["ssh_host"]
    ssh_port = int(cfg["ssh"].get("ssh_port", "22"))
    ssh_user = cfg["ssh"]["ssh_user"]
    ssh_key = cfg["ssh"]["ssh_key"]

    mysql_db = cfg["database"]["database"]
    mysql_pw = cfg["database"]["password"]
    mysql_user= cfg["database"]["user"]

    sql_raw = cfg["query"].get("sql", "")
    sql_statement = sql_raw.strip()
    if not sql_statement.endswith(";"):
        sql_statement += ";"

    spreadsheet_id = cfg["google_sheet"]["sheet_id"]
    sheet_tab = cfg["google_sheet"]["tab_name"]

    print("🔗 Connecting to SSH...")
    key = paramiko.RSAKey.from_private_key_file(ssh_key)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(ssh_host, port=ssh_port, username=ssh_user, pkey=key, timeout=30)

    chan = client.invoke_shell()
    time.sleep(0.8)

    print(f"⚡ Starting {mysql_user}...")
    chan.send(mysql_user+ "\n")

    # wait for password prompt and send it
    wait_for_text(chan, ("Password:", "Enter Password:"), timeout=20)
    chan.send(mysql_pw + "\n")

    # wait for mysql prompt (may include db name)
    wait_for_text(chan, ("mysql>", f"mysql({mysql_db})>"), timeout=20)

    # ensure DB selected
    chan.send(f"USE {mysql_db};\n")
    wait_for_text(chan, ("mysql>", f"mysql({mysql_db})>"), timeout=10)

    # send SQL (multi-line SQL from config is sent as a single block)
    print("🛢 Executing SQL Query...")
    chan.send(sql_statement + "\n")

    # wait for the mysql prompt re-appearance (indicates query complete)
    raw = wait_for_text(chan, ("mysql>", f"mysql({mysql_db})>"), timeout=60)

    # read any remaining buffer
    time.sleep(0.4)
    if chan.recv_ready():
        raw += chan.recv(32768).decode(errors="ignore")

    # close connection gracefully
    try:
        chan.send("exit;\n")
    except Exception:
        pass
    client.close()

    # ---------------- parse table ----------------
    header, rows = parse_mysql_ascii_table(raw)
    # print(f"header after parsed {header,rows}")
    if not header and not rows:
        print("❌ Couldn't find a table in MySQL output. Raw output below:")
        print(raw)
        raise RuntimeError("No table parsed from MySQL output.")

    # debug
    print(f"Parsed header ({len(header)} cols): {header}")
    print(f"Parsed {len(rows)} rows.")

    # prepare values for sheets (header first)
    values = [header] + rows

    # ---------------- update Google Sheet ----------------
    service = get_sheets_service()

    gid = get_sheet_id_by_name(service, spreadsheet_id, sheet_tab)
    if gid is None:
        raise RuntimeError(f"Sheet/tab '{sheet_tab}' not found in spreadsheet {spreadsheet_id}")

    print("📤 Clearing existing sheet values...")
    clear_sheet_values(service, spreadsheet_id, sheet_tab)

    print("🧹 Removing filter if present...")
    remove_basic_filter(service, spreadsheet_id, gid)

    print("📥 Writing header + rows to sheet...")
    write_values(service, spreadsheet_id, sheet_tab, values)

    print("✳️ Making header bold...")
    bold_header(service, spreadsheet_id, gid, len(header))

    print(f"✅ Done — wrote {len(rows)} rows + header to '{sheet_tab}'")
    end_time = time.time()
    elapsed = end_time - start_time
    mins = int(elapsed // 60)
    secs = elapsed % 60
    print(f"\n⏱ Total execution time: {mins} min {secs:.2f} sec")


if __name__ == "__main__":
    main()
