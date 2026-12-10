This README is generated based on the initial public release of the code except for this introduction. Obviously there are a lot of places this project can go. 
I went for a basic UI with nothing too flashy just to establish the project. There are a lot of places I'd like to take this, but I'm also interrested to see what other 
people would like to do with this application. The sky's the limit to be sure!

PingOne UserManager (v0.865 - Alpha)

⚠️ **Alpha Release**: Version 0.865 improves LDAP group export and graphical DN browsing, profile handling, and group workflow navigation. Please report issues or send requests—thank you!

**Version 0.865 Updates**:

- Incremental graphical LDAP DN browsing with automatic domain expansion and retryable errors
- LDAP Directory → CSV exports group names and DN keys only; successful AD referrals are handled correctly
- Saved LDAP connections survive profile migration, and streamlined Group import/export actions leave LDAP-only workflows available without PingOne credentials
- Improved macOS menu routing and screen-relative main-window and group-dialog sizing

**Last updated:** 2026-12-10 14:10:24 EST EST (UTC-05:00)

PingOne UserManager is a robust, cross-platform desktop application designed for IT administrators to manage PingOne identity environments. It simplifies complex administrative tasks like bulk user deletion, nested attribute editing, and environment synchronization through a clean, multi-threaded GUI.

🚀 Key Features
Multi-Profile Support: Manage multiple PingOne environments (Dev, Staging, Prod) with easy switching. Use the Profile Manager (File → Manage Profiles) to view all configurations and delete unwanted profiles.

Hardware-Backed Security: Sensitive Client Secrets are never stored in plain text; they are vaulted in the OS-native keychain (Windows Credential Manager, macOS Keychain, or Linux Secret Service). On macOS, the app prefers the native Keychain path and supports Touch ID-capable authentication prompts when available.

Dynamic Attribute Editor: A recursive JSON editor that flattens nested PingOne identity objects for easy modification.

Delta-Patching: Updates are sent via HTTP PATCH, sending only the fields you changed to preserve data integrity.

Bulk Operations: Select and delete multiple users simultaneously with a safe, queued background worker.

Live Statistics: Real-time dashboard showing total user and population counts.

Color Schemes: Choose Light, Dark, Solarized Light/Dark, Dracula, Nord, or Classic Blue (white text on blue) in File → Preferences. The selected scheme is saved across sessions; Cmd+D / Ctrl+D toggles Light and Dark.

🛠️ Technical Architecture
The application uses a Non-Blocking Worker Pattern. All API communications are handled by QRunnable workers in a dedicated thread pool, ensuring the interface remains responsive even when fetching thousands of users.

📋 Prerequisites
Python 3.9 or higher

A PingOne Environment ID

A Worker App with Client Credentials grant type and sufficient Roles (e.g., Identity Admin).

📥 Installation

**Quick Setup (Recommended):**

Use the automated setup scripts:
- **macOS/Linux**: `./setup.sh`
- **Windows**: `setup.bat`

On Windows, run `run.bat` to create or reuse `.venv`, install
`requirements.txt`, and start the application. The launcher prefers Python 3.14
when available; some dependencies may require build tools on newer Python versions.

**Manual Installation:**

Clone the repository:

```bash
git clone https://github.com/your-org/pingone-usermanager.git
cd pingone-usermanager
```

Create a virtual environment:

```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Optional (local JSON Schema validation):
```bash
pip install jsonschema
```
The project includes an example `user_schema.json` in the repository root. If `jsonschema` is installed and the schema file is present, the app can validate CSV/LDIF entries locally before attempting server-side creation.

For detailed installation instructions including automated setup scripts, see [INSTALL.md](INSTALL.md).

📦 Distribution
To package the application as a standalone executable for Windows, macOS, or Linux, see [PACKAGING.md](PACKAGING.md) for comprehensive packaging and distribution instructions.

🚦 Getting Started
Launch the App:

Bash
python usermanager.py
Configure a Profile:

Navigate to the Configuration tab.

Enter your Environment ID, Client ID, and Client Secret.

Select **Test Credentials** under Action and click **Execute** to test the connection.
Then select **Save Profile** and click **Execute** to save it. Scroll the Configuration
tab if its controls do not fit in the window.

macOS Keychain Notes:

- Secrets are saved under the service name `pingone_usermanager`.
- The app caches loaded secrets in memory for the current session to reduce repeated Keychain prompts.
- Use Configuration -> Action -> Keychain Diagnostics to view backend status, Touch ID capability, and per-profile keychain item checks (no secret values are displayed).
- Use Configuration -> Action -> Apply Keychain ACL To All Profiles to re-save all profile secrets with the app's current ACL policy in one click.

Sync Data:

Select **Connect** under Action and click **Execute**. The app will fetch your population mapping and user list.

Manage Users:

Double-click a row to edit a user's full attribute set.

Use Ctrl+Click or Shift+Click to select multiple users for deletion.

Customize Columns:

The default column display includes: UUID, First Name, Last Name, Email, and Population (in that order).

Column settings are saved per-profile, allowing different column configurations for different environments.

Use Settings → Select Columns (Cmd/Ctrl+K) to customize which attributes appear in the table.

Column Selection Dialog features:
  - **Select All**: Check all available columns
  - **Clear All**: Uncheck all columns (except required UUID)
  - **Reset to Defaults**: Restore the default column set

Use Settings → Revert to Default Columns to quickly reset your column selection.

The active profile name is displayed in the status bar for easy reference.

Customize Appearance:

Choose a color scheme in File → Preferences. The selection is saved immediately, even if you cancel the dialog, and restored on restart. Use Cmd+D / Ctrl+D to quickly toggle between Light and Dark.

Exporting Users

- Export CSV: In the User Management toolbar click `Export CSV` to save users to a CSV file. The exported columns follow your current column selection.
- Export LDIF: Click `Export LDIF` to create a simple LDIF file (one entry per user). LDIF includes common fields and flattened nested attributes.

Importing Users

- Import CSV: Use the `Import CSV` button in the User Management toolbar to create or update users. Map file columns to PingOne attributes in the mapping dialog; matching headers and common aliases are suggested. List-valued attributes are stored as JSON strings in exported CSV files and parsed during import.
- Import/Export Database: Define database connections via **File → Manage DB Connections** or the button on the Configuration tab. Supported backends are MSSQL, MySQL, and Oracle via JDBC only. Prerequisites: install `jaydebeapi` and `JPype1`, then set Driver Path to the correct JDBC `.jar` file for your database vendor (`mssql-jdbc`, `mysql-connector-j`, or `ojdbc`). The recommended on-disk layout is `drivers/mssql/mssql-jdbc-13.4.0.jre11.jar`, `drivers/mysql/mysql-connector-j-9.0.0.jar`, and `drivers/oracle/ojdbc11.jar`. For MSSQL, the connection dialog includes **Encrypt Mode** (`Auto`, `On`, `Off`) so you can require TLS or use compatibility fallback behavior on older/non-TLS listeners. See `INSTALL.md` for vendor download URLs, `JAVA_HOME` setup, verification commands, and quick-start UI values for MSSQL, MySQL, and Oracle. Once a connection is configured, the `Import DB` / `Export DB` buttons on the User Management toolbar open a mapping dialog that lets you map table columns to PingOne attributes (or vice versa).
- Import LDIF: Use the `Import LDIF` button to import simple LDIF files and map their attributes to PingOne fields. The importer accepts attribute names where dots may have been replaced by hyphens (e.g., `name-given`), and attempts to convert them back to nested attributes.

### Importing and Exporting Groups

- Group CSV imports use typed rows and require nonempty, unique source headers. Map a source column to `record_type`; it need not have that name in the file. The full standard header is:
  `record_type,group_key,name,scope,description,external_id,child_key,parent_key,username,user_id,members`
- Use `group` rows with a unique `group_key` and `name`, `nesting` rows with `child_key` and `parent_key`, and `membership` rows with `group_key` and `username` or `user_id`. Referenced users must already exist in PingOne.
- LDAP Directory → CSV group export writes group rows only: each has the LDAP DN as its key and the group name. It does not export descriptions, members, or nesting; use the separate member operations for direct memberships. Keep the Active Directory domain root as the group base DN to include all domain groups; successful referrals to DNS or configuration partitions are ignored. Choose an OU-specific base only to intentionally narrow the export.
- To choose a group or user search base graphically, click **Browse...** beside its DN field. The domain partition expands automatically and each entry loads one directory level at a time. Use **Show only Organizational Units** to limit the display to OUs. If a load fails, collapse and re-expand the entry to retry; its error remains visible below the tree.
- Before importing, map source columns to group fields; each target may be mapped only once. The mapping can be remembered for the active profile.
- Both CSV and LDAP group imports share the same normalized hierarchy plan. **Import Review** lists new groups parent-first, with hierarchy depth, parent→child relationships, and resolved PingOne population. **Create Groups** creates all group shells in that order before nesting groups and adding direct users. Circular references and missing parents stop the import before writes; planning errors appear in the review and `connection_errors.log`, which also records population/review decisions and sanitized group API method/path/status responses without authorization headers or payload bodies.
- Click `Download CSV Template` on the Groups page to save the standard header; add data rows before importing. A group's `members` cell normally contains a JSON array such as `["alice","bob"]`; leave the delimiter prompt blank for this application-export format. For third-party cells such as `alice;bob`, enter `;` instead—not the CSV column comma—and use a backslash to escape a literal delimiter.
- For source groups without a population assignment, the selector preselects **Environment-wide (no population)** in the current PingOne environment. This is recommended for LDAP imports. Choose a named PingOne population only for population-specific groups: their users must belong there and nesting must be compatible. This is population assignment, not access permissions, and can be changed later in PingOne if needed. Explicit source scopes are preserved; conflicting existing groups are not modified.
- Imports are additive by default. You can select existing groups for replacement of direct memberships and review the planned removals before applying them.

For example, this defines a group and adds an existing user:

```csv
record_type,group_key,name,username
group,engineering,Engineering,
membership,engineering,,alice
```

Logging Options

- Settings -> Show Log Files opens the log index dialog.
- Each log viewer includes command buttons for `Set Log Level`, `Reset Log`, `Save Log As`, and `Refresh`.
- API Capture includes `Set Log Level`, `Reset`, and `Save` controls directly in the capture window.
- Menu shortcuts for log maintenance remain under Logs: `Clear All Logs` and `Archive Logs...`.
- Connection logs are plain text and do not support level changes; API and credentials logs do.

Developer Note
------------

- Help Docs: When you change UI behavior, help dialogs, or import/export semantics, update the relevant help text in the UI (`show_*_help`), this `README.md`, and `DEVELOPMENT_RULES.md` so users always see accurate guidance.
	See DEVELOPMENT_RULES.md for the formal rule.


---

## 🎯 Latest Updates (November 2026)

### ✅ LDAP Certificate Management (v0.859)

**New Features:**
- **Certificate Acceptance Dialog**: When connecting to LDAPS servers (port 636), users are prompted to accept or reject the server's SSL certificate
- **Certificate Details Viewer**: View full certificate information including:
  - Subject and Issuer (DN format)
  - Validity dates
  - Self-signed indicator
  - Expiration status
  - SHA-256 fingerprint
  - Copy fingerprint button for easy sharing
- **Self-Signed Certificate Support**: Automatically saves accepted certificates for group transfer operations
- **Certificate Verification**: Group transfer LDAP connections use saved certificates with proper TLS validation

**Technical Improvements:**
- Fixed cryptography library deprecation warnings (`not_valid_before_utc`, `not_valid_after_utc`)
- Fixed certificate fingerprint calculation using `hashes.SHA256()` from cryptography
- Cross-platform monospace font optimization:
  - macOS: Monaco
  - Windows: Consolas
  - Linux: DejaVu Sans Mono
  - Eliminates Qt font warning (~105ms startup delay)

### ✅ Critical Bug Fix: 'lazy_import' Error
The "'lazy_import' object is not callable" error that prevented credential testing has been **completely resolved**.

**Solution**: Switched from async httpx to synchronous httpx for UI operations. This eliminates event loop conflicts with PySide6.

**Impact**: Connection testing now works reliably with clear success messages showing which PingOne instance you're connected to.

### ✨ Enhanced Connection Feedback
- Test Credentials now shows: `"Token obtained successfully.\nConnected to: ProfileName"`
- Connect status displays: `"Connected to: ProfileName"`
- Clear indication of which instance you're working with

### 🚀 Improved App Startup
New cleanup scripts ensure only one app instance runs at a time:
- `./cleanup_and_run.sh` - Closes old instances, starts fresh (Bash)
- `python3 cleanup_and_run.py` - Cross-platform cleanup runner (Python)

### 📚 Operational Rule
**Before starting a new instance of the app, close any old instances first.**

Use the cleanup scripts to do this automatically:
```bash
./cleanup_and_run.sh    # Recommended
# or
python3 cleanup_and_run.py    # Cross-platform
```

## 🚀 Quick Start (Updated)

```bash
# Option 1: Clean start (recommended)
./cleanup_and_run.sh

# Option 2: Standard start (if no old instances)
./run.sh

# Option 3: Cross-platform
python3 cleanup_and_run.py
# or
python3 run.py
```

## 📖 Documentation

### Setup & Running
- `CLEANUP_AND_RUN_GUIDE.md` - Using cleanup scripts
- `TEST_RUNNER_README.md` - Using standard runners
- `RUNNER_USAGE.txt` - Quick reference

### Technical Details
- `FINAL_RESOLUTION.md` - 'lazy_import' fix explanation
- `SYNC_METHOD_FIX.md` - Implementation details
- `CONNECTION_SUCCESS_MESSAGES.md` - Feature documentation

## ✅ All Features Working

✅ **Connection Testing** - No more 'lazy_import' errors  
✅ **Instance Feedback** - Shows which PingOne environment you're connected to  
✅ **Groups Management** - Import/Export from CSV and LDAP with certificate support
✅ **Certificate Management** - Accept and view LDAPS certificates with self-signed support
✅ **Profile Management** - Multiple profiles with Keychain integration  
✅ **User Management** - View, search, and manage users  
✅ **Bulk Operations** - Delete multiple users simultaneously  
✅ **Color Schemes** - Light, Dark, Solarized, Dracula, Nord, and white-on-blue options with persistence
✅ **LDAP Directory Browser** - Browse LDAP directory structure
✅ **Group Transfer** - Migrate groups from LDAP with certificate verification

## 🧪 Testing

```bash
./cleanup_and_run.sh
# Configuration tab → Enter PingOne credentials → Test Credentials
# Expected: Success message with instance name (no errors!)
```

## 🎉 Production Ready

The application is fully functional and tested. All known issues have been resolved. Ready for production deployment.

