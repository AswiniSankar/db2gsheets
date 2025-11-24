### db2gsheets
A Python automation script to fetch data from a remote MySQL database via SSH and update it into a Google Sheet.

#### Features

- Connects securely to a remote MySQL database over SSH using Paramiko.
- Executes a SQL query defined in a configuration file.
- Parses MySQL ASCII table output robustly.
- Updates Google Sheets with query results:
  - Clears existing values in the target sheet.
  - Writes new header and data rows.
  - Formats the header row as bold.
- Handles authentication with Google Sheets using OAuth2.
- Suitable for automation with `cron` or `anacron`.

---

#### Requirements

- **Python** 3.8+
- **Python packages**:

```bash
pip install paramiko google-api-python-client google-auth-httplib2 google-auth-oauthlib
```

Google OAuth credentials (client ID and secret) exported in your environment:
```bash
export GOOGLE_CLIENT_ID="your-client-id"
export GOOGLE_CLIENT_SECRET="your-client-secret"
```

#### Configuration

Create a `config1.ini` file with the following sections:
```bash
[ssh]
ssh_host = your_ssh_host
ssh_port = 22
ssh_user = your_ssh_user
ssh_key = /path/to/private/key

[database]
user = readdb2
password = your_db_pass
database = your_db_name

[query]
sql = SELECT * FROM your_table;

[google_sheet]
sheet_id = your_google_sheet_id
tab_name = Sheet1
```

#### Usage

Run the script directly:
```bash
python3 update_gsheet_from_rds_final.py
```
#### Workflow:
1. Connects to the SSH host.
2. Authenticates and connects to the MySQL database.
3. Executes the SQL query from the configuration.
4. Parses the ASCII table output into header and rows.
5. Updates the Google Sheet with the results, formatting the header row.

#### Example Output
```terminal
🔗 Connecting to SSH...
⚡ Starting readdb2...
🛢 Executing SQL Query...
Parsed header (5 cols): ['ID', 'Name', 'Email', 'Status', 'Created_at']
Parsed 120 rows.
📤 Clearing existing sheet values...
🧹 Removing filter if present...
📥 Writing header + rows to sheet...
✳️ Making header bold...
✅ Done — wrote 120 rows + header to 'Sheet1'

⏱ Total execution time: 0 min 3.42 sec
```
##### Google Sheet before and after:
| ID | Name  | Email                                   | Status   | Created_at |
| -- | ----- | --------------------------------------- | -------- | ---------- |
| 1  | John  | [john@mail.com](mailto:john@mail.com)   | Active   | 2025-11-24 |
| 2  | Alice | [alice@mail.com](mailto:alice@mail.com) | Inactive | 2025-11-23 |

#### Automation (Cron / Anacron)
##### Using cron:
Edit crontab:
```bash
crontab -e
```
Run at 11:50 AM, Monday to Friday
```
50 11 * * 1-5 /usr/bin/python3 /path/to/update_gsheet_from_rds_final.py >> /path/to/logfile.log 2>&1
```
Check if cron is running:
```bash
systemctl status cron
```
View cron logs:
```bash
grep CRON /var/log/syslog
```

#### Troubleshooting

##### MySQL Connection Issues
- Verify SSH host, username, and key are correct.
- Ensure MySQL user exists and has the proper password.

#### No Table Parsed / Empty Results
- Check your SQL query in the `[query]` section of `config1.ini`.
- Make sure the query outputs a proper ASCII table format (not empty).

#### Google Sheets API Errors
- Ensure `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` environment variables are set.
- Confirm OAuth token `token.json` is valid or remove it to regenerate.

#### Cron Job Not Executing
- Ensure the script is executable:  
  ```bash
  chmod +x update_gsheet_from_rds_final.py
- Use absolute paths for Python and script in the cron entry.
- Redirect stdout/stderr to a log file to debug, for example:
  ```bash
  /usr/bin/python3 /path/to/update_gsheet_from_rds_final.py >> /path/to/logfile.log 2>&1
  ```
