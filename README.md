# Student Calculator

Student Calculator is a small calculator web app for students. It is built with Flask and SQLite, and the frontend uses plain HTML, CSS and JavaScript. Calculations run on the server, and each successful result is kept in a persistent history. See `docs/PRD.md` for the requirements and `docs/architecture.md` for the design.

## Features

- Basic operations: `+`, `-`, `×`, `÷`, `%` and decimal numbers, with normal precedence (`×` and `÷` before `+` and `-`).
- A 19-key keypad: digits `0`–`9`, `.`, `÷ × - + %`, `AC`, `DEL` and `=`. It also works from the keyboard.
- The display shows the expression and its result.
- Calculations are safe and run on the server. There is no Python `eval`: a whitelist tokenizer feeds a recursive-descent parser.
- Clear error messages: "Cannot divide by zero" and "Invalid expression".
- A persistent SQLite history, newest first, at most 50 entries. It survives restarts and has a Clear History button.
- A responsive layout: the history is on the right at 768px and wider, and below the calculator on smaller screens.

## Usage

### Using the calculator

- Click the keys or type them. `*` is entered as `×` and `/` as `÷`. `Enter` or `=` calculates, `Backspace` deletes the last character and `Escape` clears everything.
- After a result, a digit starts a new expression and an operator continues from the result (for example `2+3=` then `×2=` gives `10`).
- Errors such as "Cannot divide by zero" or "Invalid expression" appear in red on the result line, and the expression is kept so you can fix it. If the server cannot be reached, you see "Network error".
- An expression can be at most 100 characters long. Extra keys are ignored.
- Keys pressed together with Ctrl, Alt or Cmd are left to the browser.

### Using the history panel

- When the page opens, it loads the saved calculations from `/api/history` and shows them newest first, as `expression = result`. At most 50 are shown.
- Each successful `=` adds its entry to the top of the list straight away, without a reload. Errors are not added.
- "No calculations yet" is shown while the list is empty.
- Clear History deletes every saved entry on the server (`DELETE /api/history`) and empties the list. There is no confirmation. If the request fails, the list stays as it was.
- If the history cannot be loaded, the panel keeps its current state and the calculator still works.

## Quick start

```bash
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000/ in your browser. See [Setup](#setup) for how to use a virtual environment.

## Requirements

- Python 3.9 or newer
- pip

Flask is the only runtime dependency, and pytest is only needed to run the tests. Both are installed from `requirements.txt`.

## Setup

From the project folder:

**PowerShell (Windows)**

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**bash (macOS/Linux, Git Bash)**

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Configuration

The app reads its settings from environment variables. All of them are optional, and `.env.example` documents each one. The app does **not** load `.env` files automatically, so you have to set the variables in your shell. Blank values use the default.

| Variable | Default | Description |
|---|---|---|
| `CALCULATOR_DB_PATH` | `calculator.db` in the project folder | Path to the SQLite database file. Missing parent folders are created. |
| `CALCULATOR_HOST` | `127.0.0.1` | Bind address. `0.0.0.0` exposes the app to your whole network. |
| `CALCULATOR_PORT` | `5000` | TCP port, an integer from 1 to 65535. |
| `CALCULATOR_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` (case-insensitive). |

Debug mode is always off, and no setting can turn it on. No secrets are needed.

**PowerShell**

```powershell
$env:CALCULATOR_PORT = "5001"
$env:CALCULATOR_LOG_LEVEL = "DEBUG"
```

**bash**

```bash
export CALCULATOR_PORT=5001
export CALCULATOR_LOG_LEVEL=DEBUG
```

## Run

```bash
python app.py
```

Then open http://127.0.0.1:5000/ (or the host and port you configured). The database file is created on first start. Press `Ctrl+C` to stop the server.

## Health check

```bash
curl http://127.0.0.1:5000/health
```

When everything works, you get `200 {"status": "ok", "database": "ok"}`. If the database cannot be reached, you get `503 {"status": "error", "database": "unavailable"}`. In PowerShell you can use `Invoke-RestMethod http://127.0.0.1:5000/health` instead.

## API

All endpoints take and return JSON.

| Method | Path | Request body | Success response | Errors |
|---|---|---|---|---|
| `POST` | `/api/calculate` | `{"expression": "12×3+4"}` | `200 {"expression": "12×3+4", "result": "40"}`. The entry is saved to the history. | `400 {"error": "Invalid expression"}` or `400 {"error": "Cannot divide by zero"}`. Nothing is saved. |
| `GET` | `/api/history` | none | `200 [{"id": 1, "expression": "...", "result": "...", "created_at": "..."}, ...]`, newest first, at most 50 items | none |
| `DELETE` | `/api/history` | none | `200 {"success": true}`. All entries are deleted. | none |

The expression is trimmed before it is evaluated and saved. A body that is not a JSON object, or that has a missing or non-string `expression`, returns `400 {"error": "Invalid expression"}`.

```bash
curl -X POST -H "Content-Type: application/json" -d '{"expression": "2+3"}' http://127.0.0.1:5000/api/calculate
curl http://127.0.0.1:5000/api/history
curl -X DELETE http://127.0.0.1:5000/api/history
```

## Running tests

With the virtual environment active, run this from the project folder:

```bash
python -m pytest
```

Add `-v` to see each test by name:

```bash
python -m pytest -v
```

`pytest.ini` limits test discovery to `tests/`. The tests use temporary databases, so your own `calculator.db` is never touched.

## Project structure

```
app.py                # create_app() factory, routes, error handlers, logging, main()
config.py             # load_config(): reads and validates CALCULATOR_* variables
database.py           # SQLite helpers and versioned schema migrations
calculator.py         # safe expression evaluator (tokenizer + recursive-descent parser)
templates/index.html  # single page: calculator (display + 19-key keypad) and history panel
static/style.css      # responsive styles (side by side at 768px+, stacked below)
static/script.js      # client script: keypad, keyboard input, = request, history panel
tests/                # pytest suite (config, database, app, UI markup, browser layout and history)
requirements.txt      # Flask, pytest
pytest.ini            # testpaths = tests
.env.example          # documents the environment variables
docs/                 # PRD and architecture
```

## Database

### Where the database is stored

- By default, the history is stored in the file `calculator.db` in the project folder (next to `app.py`). It is created on first start.
- Set `CALCULATOR_DB_PATH` to use another file. Missing parent folders are created.
- The file is ignored by git.
- To reset the history, use Clear History, or stop the app and delete the file.
- The tests use temporary databases and never touch this file.

### Schema and migrations

The data lives in a single SQLite table, `history`. The schema version is stored in `PRAGMA user_version`. Each time the app starts, it applies any pending migrations from `database.MIGRATIONS`. Migrations only add to the schema and never drop or rewrite data. A `calculator.db` created before versioning was added is upgraded in place.

## Logging and troubleshooting

Log lines go to the console in the format `time LEVEL logger: message`. On start-up the app logs the database path and the URL it is listening on. Set `CALCULATOR_LOG_LEVEL=DEBUG` for more detail.

Errors under `/api/*` and `/health` come back as JSON, `{"error": "<reason>"}`. Unexpected errors return a generic `500` message. The full traceback is logged on the server and never sent to the client.

- **Port already in use**: another program is using the port. Stop it, or pick a different port with `CALCULATOR_PORT`.
- **`Configuration error: ...` and exit code 2**: an environment variable has an invalid value, such as a non-numeric port or an unknown log level. The message names the variable. Fix or unset it.
- **Exit code 1 with "Could not initialise database"**: the database path cannot be created or opened. Check `CALCULATOR_DB_PATH` and the folder permissions.

## Manual UI checklist

Open the page and use your browser's dev tools (responsive / device mode) to check the layout:

- [ ] At 1280px wide, the calculator is on the left and the history panel is on the right, with their tops aligned.
- [ ] At exactly 768px wide, they are still side by side.
- [ ] At 767px wide, the history panel is below the calculator.
- [ ] At 360px wide, the history is below the calculator, all 19 keys are visible, and the page does not scroll sideways.
- [ ] The keys are colour-coded: plain number keys, indigo operators (`÷ × - + %`), orange `AC`/`DEL` and a solid indigo `=`. `0` is twice as wide.
- [ ] Pressing `Tab` moves through the keys and the Clear History button, and each one shows a clear focus outline.
- [ ] With an empty history, the history panel shows "No calculations yet".

Then check the buttons and the keyboard:

- [ ] Clicking `1 2 × 3 + 4` shows `12×3+4` on the top line. `=` shows `40` below it.
- [ ] After a result, pressing `7` starts a new expression. Pressing `×` instead continues from the result.
- [ ] `AC` clears the display back to `0`. `DEL` removes the last character.
- [ ] `8÷0=` shows "Cannot divide by zero" in red and keeps `8÷0`. `5+=` shows "Invalid expression".
- [ ] `=` on an empty display does nothing, and pressing `=` again right after a result sends no second request.
- [ ] Typing `12*3+4` and pressing `Enter` gives `40`. `Backspace` deletes and `Escape` clears.
- [ ] With the Clear History button focused (via `Tab`), `Enter` activates that button instead of calculating.
- [ ] The browser console shows no errors while you use the keypad normally.

Then check the history panel:

- [ ] `6×7=` adds `6×7 = 42` to the top of the history at once, and "No calculations yet" disappears.
- [ ] `1+1=` then puts `1+1 = 2` above `6×7 = 42`. `8÷0=` adds nothing.
- [ ] After a page reload, the entries are still there, newest first.
- [ ] Clear History empties the list and shows "No calculations yet" again. After a reload, the list is still empty.
- [ ] At 360px and 1280px, long entries wrap inside the panel, the page does not scroll sideways, and a long list scrolls inside the panel.
