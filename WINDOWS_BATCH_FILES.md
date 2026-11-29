# Windows Batch Files for PingOne User Manager

This document describes the Windows batch file versions of the shell scripts used to run the PingOne User Manager application on Windows.

## Files

### `run.bat`
Creates or reuses `.venv`, installs the requirements, and runs the application.

**Features:**
- Creates a virtual environment if needed, preferring Python 3.14 when available
- Installs the packages declared in `requirements.txt`
- Runs the application (`app.py`)
- Stops and reports errors if environment creation or installation fails

**Usage:**
```bash
run.bat
```

### `cleanup_and_run.bat`
Terminates any existing Python instances, then starts a fresh one.

**Features:**
- Detects running Python instances
- Terminates old instances forcefully
- Waits briefly for cleanup
- Calls `run.bat` to start fresh instance

**Usage:**
```bash
cleanup_and_run.bat
```

## Windows Compatibility

### Python Virtual Environment
The launcher uses a virtual environment at `.\.venv`
- Create with: `py -3.14 -m venv .venv`
- Automatically created by `run.bat` if missing
- Uses Windows-specific paths: `.venv\Scripts\python.exe`
- Falls back to `python` on PATH if Python 3.14 is unavailable. Some dependencies may require build tools with newer Python versions.

### Dependencies
Installs automatically via pip from `requirements.txt`.

## Equivalent Shell Scripts

| Windows Batch | macOS/Linux Shell | Purpose |
|---------------|-------------------|---------|
| `run.bat` | `run.sh` | Setup and run application |
| `cleanup_and_run.bat` | `cleanup_and_run.sh` | Kill old instances and restart |

## Troubleshooting

### "Python not found"
- Ensure Python 3.11+ is installed and in PATH
- Run: `python --version`
- If not found, install from https://www.python.org

### "Virtual environment error"
- Check that `.venv\Scripts\python.exe` exists and works.
- If the environment is broken, rename it and run `run.bat` to create a new one.

### "Permission denied" on file execution
- Right-click `.bat` file → Properties → Unblock checkbox
- Or run PowerShell as Administrator:
  ```powershell
  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
  ```

### "Module not found" error
- Run `run.bat` to install dependencies
- If specific module fails:
  ```bash
  python -m pip install <package_name>
  ```

## Advanced Usage

### Running from PowerShell
```powershell
# Run application
.\run.bat

# Clean restart
.\cleanup_and_run.bat
```

### Running from Command Prompt
```cmd
REM Run application
run.bat

REM Clean restart
cleanup_and_run.bat
```

## Technical Details

### Virtual Environment Activation
The launcher runs `.venv\Scripts\python.exe` directly; activation is not needed.

### Process Termination
Windows batch uses: `taskkill /PID %%A /F`

Equivalent to bash: `kill -9 "$PID"`

### File Paths
Windows batch uses backslashes and handles:
- `%~dp0` - Script directory (with trailing backslash)
- `%VENV_PATH%` - Virtual environment directory
- `cd /d` - Change drive and directory

## Development Notes

The Windows batch files provide feature parity with their shell script counterparts:

1. **Virtual Environment Management** - Create, detect, and activate
2. **Dependency Checking** - Verify and install required packages
3. **Process Management** - Detect and terminate old instances
4. **User Feedback** - Colored status messages and progress indicators
5. **Error Handling** - Graceful fallbacks and error reporting

The color implementation uses ANSI escape sequences which are natively supported by modern Windows terminals.

## See Also

- [run.sh](run.sh) - Original shell script version
- [cleanup_and_run.sh](cleanup_and_run.sh) - Original shell script version
- [README.md](README.md) - Main project documentation
