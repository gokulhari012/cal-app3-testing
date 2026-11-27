# Student Calculator – Architecture

Source documents: `requirements/brief.md`, `docs/PRD.md`

## 1. Architecture style

The app is a small **monolithic Flask application** with server-rendered HTML for the single page, a small JSON API for calculations and history, and plain JavaScript on the client.

```
Browser (index.html + style.css + script.js)
   │  fetch() JSON
   ▼
Flask app (app.py)  ── routes, validation, JSON responses
   ├── calculator.py ── pure, safe expression evaluator (no I/O)
   └── database.py   ── sqlite3 helpers (no Flask imports)
          │
          ▼
     calculator.db (SQLite file)
```

Layering rules:
- `calculator.py` is pure Python with no Flask and no database code. It can be unit-tested on its own.
- `database.py` uses only `sqlite3`, `datetime` and `contextlib`. Every function takes the database path as its first argument, so it does not depend on Flask.
- `app.py` is the only module that imports Flask. It wires the other two modules together.
- There is no ORM, no blueprints, no frontend framework and no build step.

## 2. Technology stack

The brief fixes the stack, so no stack decision needs approval.

| Layer | Choice | Reason |
|---|---|---|
| Language | Python 3.9+ | Required by the brief. Flask 3 supports it. |
| Web framework | Flask 3.x (`Flask>=3.0,<4.0`) | Required. Small, and has a built-in test client. |
| Database | SQLite via the stdlib `sqlite3` module | Required. No server and no extra dependency. Data persists in a file. |
| Arithmetic | stdlib `decimal.Decimal` | Exact decimal arithmetic, so `0.1+0.2` gives `0.3` without float noise. |
| Frontend | HTML5, CSS3 (Grid/Flexbox, media queries), vanilla ES2017 JS (`fetch`, `async/await`) | Required. No build step. |
| Tests | pytest (`pytest>=8.0`) | The only test dependency. Works with Flask's test client. |

`requirements.txt`:
```
Flask>=3.0,<4.0
pytest>=8.0
```

## 3. Project structure

```
app.py                  # create_app() factory + routes + error handlers + main() runner
config.py               # load_config(environ) – reads CALCULATOR_* env vars (stdlib only)
calculator.py           # tokenizer + recursive-descent parser + formatter
database.py             # init_db (versioned schema), ping, add_entry, get_history, clear_history
templates/index.html    # single page (calculator + history panel)
static/style.css        # responsive styles
static/script.js        # UI state, button/keyboard handling, fetch, history rendering
tests/conftest.py       # shared fixtures (tmp DB, app, client)
tests/test_config.py
tests/test_database.py
tests/test_calculator.py
tests/test_app.py
requirements.txt
pytest.ini              # testpaths = tests
.env.example            # documents CALCULATOR_* variables (no secrets)
README.md
.gitignore              # calculator.db, .env, __pycache__/, .pytest_cache/, venv/, .venv/
```

### 3.1 Configuration (`config.py`, added by task #38)

`config.py` uses only the standard library and never imports Flask. `load_config(environ=None)` reads
from `os.environ` by default (tests pass a plain dict) and returns
`{"DATABASE", "HOST", "PORT", "LOG_LEVEL"}`. Invalid values raise `ConfigError(ValueError)` with a clear message (fail fast at startup).

| Variable | Default | Validation |
|---|---|---|
| `CALCULATOR_DB_PATH` | `<project folder>/calculator.db` | non-empty after strip |
| `CALCULATOR_HOST` | `127.0.0.1` | non-empty after strip |
| `CALCULATOR_PORT` | `5000` | integer 1–65535 |
| `CALCULATOR_LOG_LEVEL` | `INFO` | one of DEBUG, INFO, WARNING, ERROR, CRITICAL (case-insensitive) |

Empty or whitespace-only values count as "not set", so the default is used. Precedence: defaults < environment < `create_app(test_config)`.
Debug mode cannot be enabled through configuration. `.env.example` is documentation only: the app does not auto-load `.env`, because that would need `python-dotenv`. The README shows how to set the variables in PowerShell and bash.

### 3.2 Logging and error handling (added by task #38)

- `app.configure_logging(level)` is called from `main()` only. It is idempotent: it adds one `StreamHandler` to the root logger only if the root logger has none, using the format `%(asctime)s %(levelname)s %(name)s: %(message)s`, and then sets the level. `create_app` sets `app.logger` to the configured level and logs `INFO` lines when the database is initialised.
- `database.py` uses `logging.getLogger(__name__)`.
- `@app.errorhandler(HTTPException)`: for paths starting with `/api/` or equal to `/health`, return `{"error": e.name}` with `e.code` (for example 404 `"Not Found"`, 405 `"Method Not Allowed"`, 413 `"Request Entity Too Large"`). For other paths, return `e` unchanged, which gives Flask's default HTML page.
- `@app.errorhandler(Exception)`: call `app.logger.exception(...)`. For API or health paths, return 500 `{"error": "Internal server error"}`. For other paths, return the plain text `"Internal server error"` with status 500. Tracebacks are never sent to the client.
- `GET /health` returns 200 `{"status": "ok", "database": "ok"}` after `database.ping(db)` succeeds. On `sqlite3.Error` it logs the error and returns 503 `{"status": "error", "database": "unavailable"}`.

## 4. Database design

There is one table. It is created on startup with `CREATE TABLE IF NOT EXISTS`, so no separate migration step is needed.

Schema versioning (the "initial migration", task #38): `database.py` defines `MIGRATIONS = [(1, "<CREATE TABLE history ...>")]` and `SCHEMA_VERSION = 1`. `init_db` reads `PRAGMA user_version`. It then applies every migration whose version is greater than the current one, in order, inside `with conn:`. After each migration it runs `PRAGMA user_version = <n>`. The value `n` is an internal integer constant, never user input. The pragma cannot take a `?` parameter. An existing `calculator.db` created without a version is still at version 0, so `CREATE TABLE IF NOT EXISTS` upgrades it safely. Future schema changes append a new entry, which keeps migrations additive and backwards compatible. `init_db` creates the parent directory of `db_path` if it is missing. `:memory:` is not supported, because each call opens a new connection.

```sql
CREATE TABLE IF NOT EXISTS history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    expression  TEXT NOT NULL,   -- as typed in the UI, e.g. "12×3+4", trimmed
    result      TEXT NOT NULL,   -- formatted result string, e.g. "40"
    created_at  TEXT NOT NULL    -- UTC ISO-8601, e.g. "2026-11-26T10:15:00+00:00"
);
```

The table has no relationships. Ordering uses `ORDER BY id DESC`, because `id` is monotonic and avoids ties when two entries share the same second. The list is capped with `LIMIT 50`.

Database file location: the default is `os.path.join(os.path.dirname(os.path.abspath(__file__)), "calculator.db")`. This is anchored to the project folder, so the file does not depend on the current working directory. You can override it with `app.config["DATABASE"]` through `create_app({"DATABASE": path})`. Tests use this to point at a `tmp_path` file.

## 5. Backend modules

### 5.1 `calculator.py`

Public API:
```python
class CalculationError(ValueError):
    """Raised with a user-facing message: 'Invalid expression' or 'Cannot divide by zero'."""

MAX_LENGTH = 100
INVALID = "Invalid expression"
DIV_ZERO = "Cannot divide by zero"

def evaluate(expression: str) -> str:
    """Return the formatted result string, or raise CalculationError."""
```

**Step 1 – Validation:**
- If the input is not a `str`, raise INVALID.
- If `len(expression) > 100`, raise INVALID. This is checked on the raw string.
- If the string is empty after `strip()`, raise INVALID.

**Step 2 – Tokenizer.** It scans character by character with a whitelist:
- Spaces are skipped.
- `×` maps to `*` and `÷` maps to `/`. `+ - * / %` become operator tokens.
- Number: read the maximal run of `[0-9.]`. The run is valid only if it contains at most one `.` and at least one digit. So `.5` and `5.` are valid, while `.` and `1.2.3` raise INVALID. The token value is `Decimal(run)`.
- Any other character raises INVALID.

**Step 3 – Parser.** It is a recursive descent parser over a token list with an index. Grammar:
```
expr    := term   (('+' | '-') term)*         # left-assoc
term    := unary  (('*' | '/') unary)*         # left-assoc
unary   := '-' unary | postfix                 # unary minus at start / after an operator
postfix := NUMBER ['%']                        # '%' → value / 100 (single % per number)
```
- After `expr` is parsed, any leftover tokens raise INVALID. Examples: `5 5`, `5%%`, `5)`.
- A missing operand raises INVALID. Examples: `5+`, `5*/2`, `*5`, `%`.
- A unary `+` is not supported, so `+5` and `5*+2` raise INVALID. This follows the PRD, which allows only unary minus.
- Division: if the divisor is `== 0`, raise DIV_ZERO before dividing. This covers `8/0`, `8÷0.0` and `8/0%`.
- Wrap the whole evaluation in `try/except (decimal.InvalidOperation, decimal.Overflow)` and raise INVALID for those.
- Use a local `decimal.Context(prec=28)` through `decimal.localcontext()` so the global state is not changed.
- Recursion depth is bounded: at most about 100 tokens because of the length limit, so a chain like `------5` stays far below Python's limit.

**Step 4 – Formatter (`format_result(d: Decimal) -> str`):**
1. `d = d.quantize(Decimal("1e-10"), rounding=ROUND_HALF_UP)`. This gives at most 10 decimal places. For very large magnitudes, if `quantize` raises `InvalidOperation`, skip this step.
2. If `d == 0`, return `"0"`. This avoids `"-0"`.
3. `s = format(d.normalize(), "f")`. This gives fixed notation without an exponent.
4. If `s` contains `.`, strip trailing `0` and then a trailing `.`.

Examples: `4/2`→`2`, `0.1+0.2`→`0.3`, `1/3`→`0.3333333333`, `2/3`→`0.6666666667`, `7.5-2.5`→`5`, `50%`→`0.5`, `200*10%`→`20`, `100+10%`→`100.1` (the PRD says % simply divides by 100), `-5+3`→`-2`, `5*-2`→`-10`, `5--2`→`7`, `1e3`→INVALID.

`eval`, `exec`, `compile` and `ast.literal_eval` must not appear anywhere in the code base.

**Implementation notes (task #39):**
- Digits are matched against the explicit set `"0123456789"`. Do not use `str.isdigit()` or `str.isdecimal()`: they accept Unicode digits such as `²` or `٣`, which would break the whitelist.
- Only the ASCII space `' '` is skipped. Tabs, newlines and other whitespace inside the expression raise INVALID. Leading and trailing whitespace only matters for the emptiness check (`strip()`); the tokenizer runs on the raw string, so `" 2 + 2 "` works.
- Comments, docstrings and messages in `calculator.py` must not contain the literal text `eval(` or `exec(` (for example "never calls eval()"). The static check in `tests/test_app.py` matches the raw text. Write "Python's built-in evaluator" or "eval/exec" (without a bracket) instead.
- Test files that check for these strings should build the needle (`"ev" + "al("`) so that a repository-wide grep finds no literal occurrence in new code.
- The tokens are `(kind, value)` tuples or a tiny `NamedTuple`. The parser is a small private class (`_Parser`) or a set of closures over a token list and an index. Private helpers start with `_`; the public names are `evaluate`, `format_result`, `CalculationError`, `MAX_LENGTH`, `INVALID` and `DIV_ZERO`.
- `CalculationError` messages are exactly `INVALID` or `DIV_ZERO`, so `str(e)` can be returned to the client as is. Internal exceptions (`InvalidOperation`, `Overflow`, `IndexError` from a missing operand) must never leak out of `evaluate`; they are converted to INVALID. Raise with `from None` so no internal traceback is chained.

### 5.2 `database.py`

```python
def init_db(db_path: str) -> None
def add_entry(db_path: str, expression: str, result: str) -> dict   # returns the saved row as a dict
def get_history(db_path: str, limit: int = 50) -> list[dict]          # newest first
def clear_history(db_path: str) -> None
```
- Each call opens its own connection with `contextlib.closing(sqlite3.connect(db_path))`, uses `with conn:` to commit, and then closes the connection. Closing matters on Windows, where open handles lock the file and break `tmp_path` cleanup.
- Set `conn.row_factory = sqlite3.Row` and convert rows with `dict(row)`.
- All SQL is parameterised (`?`). The `limit` value is also bound as a parameter.
- `created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")`.

### 5.3 `app.py`

```python
def create_app(config: dict | None = None) -> Flask:   # renamed from test_config in task #41 (see 5.4)
    app = Flask(__name__)
    app.config.from_mapping(DATABASE=DEFAULT_DB_PATH, MAX_CONTENT_LENGTH=16 * 1024, JSON_AS_ASCII=False)
    if test_config: app.config.update(test_config)
    database.init_db(app.config["DATABASE"])
    # register routes (inner functions or add_url_rule)
    return app

if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=False)
```

Notes:
- Use `from __future__ import annotations` or `Optional[dict]` so the code still runs on Python 3.9.
- `JSON_AS_ASCII` is ignored by Flask 3. If you want `×` and `÷` to appear unescaped, set `app.json.ensure_ascii = False`. This is cosmetic only, because both forms decode the same way.

### 5.4 API endpoints in `app.py` (task #41)

Task #41 builds on the existing factory from task #38: config loading, logging, `/health` and the JSON error handlers. It does not rewrite them.

**Factory signature.** REQ-003 asks for `create_app(config=None)`. A parameter named `config` would shadow the `config` module inside the function, so change the import to `import config as app_config`. Update its four uses: the `configure_logging` default, `create_app`, and the `load_config` and `ConfigError` calls in `main()`. Then rename the parameter `test_config` to `config`. Existing callers pass the dict positionally, so they keep working, and `create_app(config={...})` also works now. Precedence stays the same (defaults < env < `config`), and `load_config()` still runs first, so invalid env still fails fast. Always call the helpers through the module (`database.init_db`, `database.add_entry`, ...), because tests monkeypatch these module attributes.

**Imports.** Add `import calculator`. `app.py` is still the only module that imports Flask.

**Routes.** Register them inside `create_app` with `@app.route`, the same way `index` and `health` are registered:

```python
@app.route("/api/calculate", methods=["POST"])
def calculate():
    data = request.get_json(silent=True)        # None for non-JSON / bad JSON / wrong content type
    expression = data.get("expression") if isinstance(data, dict) else None
    if not isinstance(expression, str):         # missing key, null, number, bool, list, ...
        return jsonify(error=calculator.INVALID), 400
    expression = expression.strip()
    try:
        result = calculator.evaluate(expression)
    except calculator.CalculationError as exc:  # message is always INVALID or DIV_ZERO
        app.logger.debug("Rejected calculation: %s", exc)
        return jsonify(error=str(exc)), 400     # nothing is saved
    entry = database.add_entry(app.config["DATABASE"], expression, result)
    return jsonify(expression=entry["expression"], result=entry["result"])  # 200

@app.route("/api/history", methods=["GET"])
def list_history():
    return jsonify(database.get_history(app.config["DATABASE"]))  # top-level list, newest first, max 50

@app.route("/api/history", methods=["DELETE"])
def delete_history():
    database.clear_history(app.config["DATABASE"])
    return jsonify(success=True)
```

Rules:
- The success status is **200** (PRD FR3), not 201. The success body has exactly the keys `expression` and `result`. The stored and returned expression is the trimmed input, with `×`/`÷` kept as sent.
- Validation errors return **400** `{"error": "<msg>"}`, where `<msg>` is exactly `"Invalid expression"` or `"Cannot divide by zero"`. `database.add_entry` is only reached after `evaluate` succeeds, so a failed request never writes a row.
- Leave the 404/405/413/500 behaviour to the existing handlers. `POST /api/history` and `GET /api/calculate` return JSON 405. A body over 16 KB returns JSON 413: `get_json(silent=True)` only swallows `ValueError`, so `RequestEntityTooLarge` still reaches the handler. A `sqlite3.Error` while saving, listing or clearing becomes the generic JSON 500 `{"error": "Internal server error"}`, and the traceback is logged on the server only.
- Do not add query parameters such as a custom limit, or new endpoints. The brief says "no APIs beyond what is necessary".
- Do not log expressions at INFO or higher. DEBUG is enough.

**Runner.** `main()` already runs `app.run(host=HOST, port=PORT, debug=False)`, with defaults of `127.0.0.1` and `5000`, and is called under `if __name__ == "__main__":`. That meets REQ-003, so leave it unchanged.

## 6. API contracts

All endpoints except `/` return JSON.

| Method | Path | Request | Success | Errors |
|---|---|---|---|---|
| GET | `/` | – | 200 HTML (`render_template("index.html")`) | – |
| GET | `/health` | – | 200 `{"status": "ok", "database": "ok"}` | 503 `{"status": "error", "database": "unavailable"}` |
| POST | `/api/calculate` | `Content-Type: application/json`, `{"expression": "12×3+4"}` | 200 `{"expression": "12×3+4", "result": "40"}`. The entry is saved. | 400 `{"error": "Invalid expression"}` or 400 `{"error": "Cannot divide by zero"}`. Nothing is saved. |
| GET | `/api/history` | – | 200 `[{"id": 3, "expression": "...", "result": "...", "created_at": "..."}, ...]`, newest first, max 50 | – |
| DELETE | `/api/history` | – | 200 `{"success": true}` | – |

`/api/calculate` logic:
1. `data = request.get_json(silent=True)`. If `data` is not a dict, or `data.get("expression")` is not a `str`, return 400 INVALID. This includes a body that is not JSON or has the wrong content type.
2. `expr = data["expression"].strip()`, then `result = calculator.evaluate(expr)`. On `CalculationError as e`, return `jsonify(error=str(e)), 400`.
3. Call `database.add_entry(db, expr, result)` and return `jsonify(expression=expr, result=result)`.

The stored and returned `expression` is the trimmed string that the UI sent, including the `×` and `÷` symbols, so history displays exactly what the user saw.

Unknown routes return 404, wrong methods return 405, and bodies larger than 16 KB are rejected with 413 by `MAX_CONTENT_LENGTH`. Under `/api/` and `/health` these errors are JSON `{"error": "<HTTP reason>"}`. Elsewhere they are Flask's default HTML pages (see §3.2).

## 7. UI modules

### 7.1 `templates/index.html`
- `<meta name="viewport" content="width=device-width, initial-scale=1">`. Link the CSS and script with `url_for('static', ...)`. Load the script with `defer`.
- Structure:
```html
<main class="app">
  <section class="calculator card" aria-label="Calculator">
    <div class="display">
      <div id="expression" class="display-expression" aria-live="polite"></div>
      <div id="result" class="display-result" aria-live="polite">0</div>
    </div>
    <div class="keypad">  <!-- 19 <button type="button"> -->
      AC(data-action=clear) DEL(data-action=delete) %(data-value=%) ÷(data-value=÷)
      7 8 9 ×
      4 5 6 -
      1 2 3 +
      0(class=span-2) .(data-value=.) =(data-action=equals)
    </div>
  </section>
  <section class="history card" aria-label="History">
    <header><h2>History</h2><button type="button" id="clear-history">Clear History</button></header>
    <p id="history-empty">No calculations yet</p>
    <ul id="history-list"></ul>
  </section>
</main>
```
- Every button uses `type="button"`. Digits and operators use `data-value`, and AC/DEL/= use `data-action`. Operator buttons get the class `op`, AC/DEL get `action`, and `=` gets `equals`. These classes drive the colour coding.
- Use the `-` (ASCII hyphen-minus) character for minus so it matches the tokenizer.

#### 7.1.1 Task #42 decisions (markup + responsive styles)

These decisions refine the sketch above. Where they differ from it, they take precedence.

- **Keep the names the existing browser tests use.** `tests/test_e2e_skeleton.py` and `tests/acceptance/test_task_38_browser.py` expect a visible heading **and** a visible `region` whose accessible name is "Student Calculator", plus the page title "Student Calculator". `tests/test_app.py` expects `class="app"` in the HTML. So the calculator section is `<section class="calculator card" aria-labelledby="app-title">` with `<h1 id="app-title" class="app-title">Student Calculator</h1>` as its first child. Do **not** use `aria-label="Calculator"`: Playwright's substring name match would not find "Student Calculator" in it. The history section is `<section class="history card" aria-labelledby="history-title">` with `<h2 id="history-title">History</h2>`. No other heading or region may contain the text "Student Calculator", because Playwright's strict mode fails when more than one element matches.
- **Stable hooks for the script task.** `#expression`, `#result` (initial text `0`), `#history-list` (an empty `<ul>`), `#history-empty` ("No calculations yet", visible by default because there is no history JS yet) and `#clear-history`. The keypad is `<div class="keypad" role="group" aria-label="Keypad">`.
- **Buttons.** There are exactly 19 `<button type="button" class="key ...">` elements inside `.keypad`, in this order, with these attributes:

  | Row | Buttons (visible text → attribute) |
  |---|---|
  | 1 | `AC`→`data-action="clear"` (`key action`), `DEL`→`data-action="delete"` (`key action`), `%`→`data-value="%"` (`key op`), `÷`→`data-value="÷"` (`key op`) |
  | 2 | `7` `8` `9` (`key digit`, `data-value` = digit), `×`→`data-value="×"` (`key op`) |
  | 3 | `4` `5` `6`, `-`→`data-value="-"` (`key op`, ASCII hyphen-minus for both text and value) |
  | 4 | `1` `2` `3`, `+`→`data-value="+"` (`key op`) |
  | 5 | `0` (`key digit span-2`), `.`→`data-value="."` (`key digit`), `=`→`data-action="equals"` (`key equals`) |

  Each button has exactly one of `data-value` or `data-action`. The accessible name is the visible text: do **not** add `aria-label` to keys, because later tests may use `get_by_role("button", name="÷")`. A `title` tooltip is fine, for example `title="All clear"` or `title="Delete last character"`. The Clear History button is outside `.keypad` and is not one of the 19.
- `templates/index.html` stays static. It has no Jinja variables except `url_for`, and no inline `<script>` or `style=""` attributes, so a future CSP stays simple.

#### 7.1.2 `static/style.css` (task #42)

- **Mobile first.** `.app { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; padding: 16px 12px; max-width: 960px; margin: 0 auto; }`. Use `minmax(0, 1fr)` rather than `1fr`, so a long unbreakable string can never widen the track.
- **Desktop.** `@media (min-width: 768px) { .app { grid-template-columns: minmax(300px, 400px) minmax(0, 1fr); gap: 24px; padding: 32px 24px; align-items: start; } }`. The breakpoint must be exactly `768px` with `min-width`, so 768px is side by side and 767px is stacked. DOM order (calculator, then history) puts the calculator on the left and the history below it on mobile. Do not use `order`, `float` or absolute positioning.
- **Never hide overflow to "fix" scrolling.** Do not use `overflow-x: hidden` on `html`, `body` or `.app`. The 360px check must pass for real. Use `overflow-wrap: anywhere` and `min-width: 0` on `.display-expression`, `.display-result`, `.history-list li` and the grid children. Do not use fixed `width` or `min-width` values above 320px, except the desktop `minmax(300px, 400px)` track. At 768px the fixed part is 300 (minimum track) + 24 (gap) + 48 (padding) = 372px, which leaves about 396px for the history column, so it fits.
- **Palette as custom properties** on `:root`: `--bg`, `--card`, `--text`, `--muted`, `--key-bg`, `--key-text`, `--op-bg`/`--op-text` (cool accent, for example indigo), `--action-bg`/`--action-text` (warm, for example coral or orange), `--equals-bg`/`--equals-text` (strong solid accent with white text), `--danger` (error text), `--radius: 18px`, `--shadow`. Every text and background pair must reach a contrast ratio of at least 4.5:1 (WCAG AA).
- **Keypad.** `display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px;`. Keys have `min-height: 56px`, `font-size: 1.25rem` or more, a rounded `border-radius: 14px`, `border: 0` and `cursor: pointer`. `.span-2 { grid-column: span 2; }`. Hover styles go inside `@media (hover: hover)`. An `:active` press effect is fine. Add a clear `:focus-visible` outline (3px, offset 2px). Put any transition inside `@media (prefers-reduced-motion: no-preference)`.
- **Display.** Right-aligned, with a tinted panel. `.display-expression` uses muted text at about 1.1rem and `min-height: 1.5em`. `.display-result` is about 2–2.25rem, bold, with `min-height: 1.3em` so the layout does not jump. Add `.display-result.error { color: var(--danger); font-size: 1.25rem; }` for the script task.
- **History.** The header is a flex row (`justify-content: space-between; align-items: center; gap; flex-wrap: wrap`). `.clear-history` uses the warm or danger style. `.history-list` has `list-style: none; padding: 0; margin: 0; overflow-y: auto; max-height: 240px` on mobile and `max-height: 420px` at 768px and wider. Its `li` items have padding, a bottom border, are right-aligned or use `space-between`, and use `overflow-wrap: anywhere`. Add a `cursor: pointer` hover style for the optional click-to-reuse feature. `.history-empty` uses muted, centred text.
- Add `[hidden] { display: none !important; }`, so the script task can toggle `#history-empty` and the list with the `hidden` attribute even though author `display` rules exist.
- Keep the existing global `box-sizing: border-box` reset and the system font stack. `.card` keeps its rounded white style. `h1` is about 1.25–1.5rem, so the title does not dominate the calculator card.

### 7.2 `static/script.js`

State: `expression = ""`, `justEvaluated = false`, `lastResult = null`.

| Input | Behaviour |
|---|---|
| digit or `.` | If `justEvaluated` is true, set `expression = ""` first. Append the character. Clear the result line, or show a live hint. |
| operator `+ - × ÷ %` | If `justEvaluated` is true and `lastResult` is set, set `expression = lastResult`. Append the operator. |
| `AC` | `expression = ""`. Set the result line to `"0"`. `justEvaluated = false`. |
| `DEL` | `expression = expression.slice(0, -1)`. `justEvaluated = false`. Clear the error or result line. |
| `=` | If the expression is empty, do nothing. Otherwise `POST /api/calculate`. On 200, show the result, set `lastResult = result` and `justEvaluated = true`, and prepend the item to the history. On 400, show `error` in the result line with the `.error` class, and keep the expression so the user can correct it. On a network error, show "Network error". |

- Ignore appends that would make the expression longer than 100 characters. The server still enforces the same limit.
- The client does no syntax validation. The server is the single authority, which keeps the logic in one place.
- Keyboard: on `keydown`, map `0-9 . + - * / %` (with `*`→`×` and `/`→`÷`), `Enter`/`=`→equals, `Backspace`→DEL, and `Escape`→AC. Call `event.preventDefault()` for handled keys. This stops a focused button from also firing a click on Enter, which would double-submit. Call `button.blur()` after each mouse click for the same reason.
- History:
  - `loadHistory()` runs on `DOMContentLoaded` and calls `GET /api/history`.
  - `renderHistory(items)` builds `<li>` elements with `textContent = `${expression} = ${result}``. It must never use `innerHTML` with server data.
  - `prependHistory(item)` inserts at the top, removes extra `<li>` elements beyond 50, and toggles the empty message.
  - Clear History calls `DELETE /api/history`. On success it empties the list and shows "No calculations yet".
  - Optional: clicking an item sets `expression = ""`, `lastResult = item.result` and `justEvaluated = true`, and shows the result.

#### 7.2.1 Task #43 decisions (calculator button logic)

These decisions refine the table above and take precedence where they differ. Task #43 covers the **keypad, display and keyboard only**. Loading, rendering and clearing the history panel belong to the history-panel task (REQ-005). Task #43 must not touch `#history-list`, `#history-empty` or `#clear-history`. Existing browser tests assert that `#history-empty` stays visible.

**Files.** Only `static/script.js` changes. `templates/index.html` and `static/style.css` already provide every hook (`#expression`, `#result`, `.keypad`, `data-value`, `data-action`, `.display-result.error`, `[hidden]`), so they stay as they are.

**Structure.** `'use strict'`, with everything inside one IIFE (or an `init()` function), so nothing is added to `window`. The script is loaded with `defer`, so the DOM is ready when it runs. Look up `#expression`, `#result` and `.keypad` once. If any of them is missing, return without throwing (the layout tests fail on any console error).

```text
const MAX_LENGTH = 100;            // same limit as calculator.MAX_LENGTH
const DIGITS = "0123456789.";      // '.' behaves like a digit
const OPERATORS = "+-×÷%";         // '%' behaves like an operator
state: expression = "", justEvaluated = false, lastResult = null,
       editSeq = 0 (bumped by every edit), inFlightSeq = 0
helpers: render(), showIdle(), showResult(text), showError(text),
         append(ch), inputDigit(ch), inputOperator(op), clearAll(), deleteLast(),
         async calculate(), handleKey(event), handleClick(event)
```

**Display rules.** `#expression.textContent = expression`. The result line is always set through `textContent` (never `innerHTML`). `showError` adds the `error` class and every other display call removes it.
- *Idle* (on load, after AC, and after an edit that leaves the expression empty): the result line shows `0`.
- *Editing* (after any digit, operator or DEL that leaves text): the result line is empty (`""`). `min-height` keeps the layout from jumping.

**Inputs.**

| Input | Behaviour |
|---|---|
| digit / `.` | If `justEvaluated`, start fresh: `expression = ""`. Then append. Example: `40` then `5` gives `5`. |
| operator `+ - × ÷ %` | If `justEvaluated` and `lastResult !== null`, set `expression = lastResult` first. Then append. Example: `40` then `+` gives `40+`. Without a previous result, it just appends, so `-5` (unary minus) works. |
| append (shared) | If `(expression + ch).length > MAX_LENGTH`, ignore the input (nothing changes). Otherwise append, set `justEvaluated = false`, bump `editSeq`, render, and show *editing*/*idle*. `×` (U+00D7) and `÷` (U+00F7) are single UTF-16 code units, so JS `.length` matches Python `len`. |
| `AC` | `expression = ""`, `justEvaluated = false`, `lastResult = null`, bump `editSeq`, *idle*. |
| `DEL` | `expression = expression.slice(0, -1)`, `justEvaluated = false`, bump `editSeq`, clear any error, then *editing* or *idle*. After a result, DEL edits the expression that was just evaluated. |
| `=` | (1) If `expression.trim() === ""`, do nothing. (2) If `justEvaluated`, do nothing. Re-posting would save a duplicate history row. (3) If a request for the unchanged expression is already in flight (`inFlightSeq === editSeq` and not 0), do nothing. This prevents double submits. (4) Otherwise call `calculate()`. |

There is no client-side syntax validation. The server is the only authority (`5+` → "Invalid expression", `8÷0` → "Cannot divide by zero").

**`calculate()`.**
```text
const seq = editSeq; inFlightSeq = seq;
try {
  res  = await fetch("/api/calculate", {method: "POST",
           headers: {"Content-Type": "application/json", "Accept": "application/json"},
           body: JSON.stringify({expression})});
  data = await res.json().catch(() => null);
  if (res.ok && data && typeof data.result === "string") {
      document.dispatchEvent(new CustomEvent("calculator:calculated",
          {detail: {expression: data.expression, result: data.result}}));   // always: the row was saved
      if (seq !== editSeq) return;                                          // user edited meanwhile: stale
      expression = data.expression (fallback: sent expression); lastResult = data.result;
      justEvaluated = true; render(); showResult(data.result);
  } else if (seq === editSeq) {
      showError(data && typeof data.error === "string" ? data.error : "Something went wrong");
      // keep expression so the user can correct it; justEvaluated stays false
  }
} catch { if (seq === editSeq) showError("Network error"); }
finally { if (inFlightSeq === seq) inFlightSeq = 0; }
```
- Errors from the server (400 messages and the generic 500 `{"error": "Internal server error"}`) are shown exactly as received, through `textContent`.
- **History hook:** the `calculator:calculated` CustomEvent on `document` is the only contract with the history-panel task. That task listens for it and prepends `expression = result`. Task #43 dispatches the event but does not render history. The event is dispatched even for stale responses, because the server has already saved the row.

**Mouse/touch.** Use one delegated `click` listener on `.keypad`: `const btn = event.target.closest("button"); if (!btn || !keypad.contains(btn)) return;`. Then route on `btn.dataset.action` (`clear`, `delete`, `equals`) or `btn.dataset.value`. Call `btn.blur()` only when `event.detail > 0` (a real pointer click). That way a later physical Enter cannot re-click the button, while keyboard users who activate a key with Space/Enter keep their focus.

**Keyboard (optional, implemented).** Use one `keydown` listener on `document`:
- Ignore the event if `event.ctrlKey || event.metaKey || event.altKey` (keeps browser shortcuts such as Ctrl+R and Ctrl+C), if `event.isComposing` is true, or if the target is an `input`, `textarea`, `select` or `[contenteditable]`.
- Map `0`–`9` and `.` to digits. Map `+`, `-` and `%` to themselves, `*` and `×` to `×`, and `/` and `÷` to `÷`. Map `Enter` and `=` to equals, `Backspace` to DEL, and `Escape` to AC. Call `event.preventDefault()` for every handled key. This stops Firefox's `/` quick-find, Backspace navigation, and a focused keypad button also firing a click on Enter.
- **Accessibility exception:** if the key is `Enter` (or `Escape`) and the focused element is a `button`, `a` or form control **outside** `.keypad` (for example `#clear-history`), do not handle it. Let the browser's default action run. Space is never handled, so it keeps activating the focused button.
- Ignore `event.repeat` for `Enter`/`=` only. Held digits and Backspace may repeat.

**Forbidden constructs.** Do not use `innerHTML`, `outerHTML`, `insertAdjacentHTML` or `document.write`. The repository-wide static checks (`tests/test_calculator_edge_cases.py` and `tests/acceptance/test_task_39_calculator.py`) also scan `.js` files for the text `eval(` / `exec(` after a non-word character. **`RegExp.prototype.exec(` would therefore fail the check, so use `String.prototype.match`, `test` or `includes` instead**. Comments must not contain those texts either. Python browser tests may use `page.evaluate(`, because that text does not match.

#### 7.2.2 Task #44 decisions (history panel and Clear History, REQ-005)

These decisions refine the "History" bullets in §7.2 and take precedence where they differ. From this task on, `#history-empty` is visible **only when the list is empty**. The note in §7.2.1 that "browser tests assert that `#history-empty` stays visible" no longer applies.

**Files.** `static/script.js` is the only production file that changes. `templates/index.html` and `static/style.css` already provide every hook (`#history-list`, `#history-empty`, `#clear-history`, `.history-list li`, `[hidden] { display: none !important; }`). The backend is unchanged: `GET /api/history` returns at most 50 rows newest first, and `DELETE /api/history` returns `{"success": true}`.

**Structure.** Add a **second, independent IIFE** after the calculator IIFE in the same file. Do not merge it into the calculator IIFE and do not change the calculator code. The only contract between the two is the `calculator:calculated` event (§7.2.1). Look up `#history-list`, `#history-empty` and `#clear-history` once. If the list or the empty message is missing, return without throwing. If only the button is missing, still load and render.

```text
const HISTORY_LIMIT = 50;          // same as database.get_history(limit=50)
state: version = 0                 // bumped by every local change (prepend, clear)
       loading = false, reloadWanted = false, clearing = false
helpers: isEntry(item), createItem(item), updateEmptyState(),
         renderHistory(items), prependHistory(item), loadHistory(), clearHistory()
```

- `isEntry(item)`: `item` is a non-null object, and `item.expression` and `item.result` are both strings. Other entries are skipped silently.
- `createItem(item)`: `li = document.createElement('li')`, `li.className = 'history-item'`, `li.textContent = item.expression + ' = ' + item.result`. **Only `textContent`**. Never `innerHTML` or the other forbidden constructs in §7.2.1.
- `updateEmptyState()`: `empty.hidden = list.children.length > 0`. The `<ul>` itself is never hidden (an empty `<ul>` has no height).
- `renderHistory(items)`: if `items` is not an array, treat it as `[]`. Remove all children (`while (list.firstChild) list.removeChild(list.firstChild)`), build the valid entries from `items.slice(0, HISTORY_LIMIT)` in a `DocumentFragment` **in the order received** (the server is already newest first, so do not re-sort), append the fragment, then call `updateEmptyState()`.
- `prependHistory(item)`: skip it if `!isEntry(item)`. Otherwise `list.insertBefore(createItem(item), list.firstChild)`, then remove `list.lastChild` while `list.children.length > HISTORY_LIMIT`, `version += 1`, and `updateEmptyState()`.

**Load on page start.** The script is loaded with `defer`, so the DOM is parsed when it runs. Call `loadHistory()` directly (this is equivalent to `DOMContentLoaded`).
```text
loadHistory():
  if (loading) { reloadWanted = true; return; }
  loading = true; const startVersion = version;
  fetch('/api/history', {headers: {'Accept': 'application/json'}})
    .then(res => res.ok ? res.json() : null)            // non-2xx: keep what is shown
    .then(data => {
        loading = false;
        if (version !== startVersion || reloadWanted) {   // list changed while the GET ran
            reloadWanted = false; loadHistory(); return;  // the server is authoritative: fetch again
        }
        if (data !== null) renderHistory(data);
    })
    .catch(() => { loading = false; });                   // network/JSON error: keep empty state, no throw
```
The re-fetch handles a calculation (or a Clear) that finishes before the first GET returns. Without it, the GET response could wipe the new row or bring back cleared rows. On a failed load the panel keeps its current state. Do not log with `console.error`, because the layout tests fail on any console error, and every promise chain must end with a `.catch`.

**Live updates.** `document.addEventListener('calculator:calculated', e => prependHistory(e.detail))`. The event is only dispatched after a 200 from `/api/calculate`, so errors (`8÷0`, `5+`, network errors) never add an item. Stale responses still add their item, because the row was saved on the server (§7.2.1).

**Clear History.**
```text
clearButton click (event):
  if (event.detail > 0) clearButton.blur();   // pointer click: a later Enter must reach "=" and not re-clear
  if (clearing) return;
  clearing = true; clearButton.disabled = true;
  fetch('/api/history', {method: 'DELETE', headers: {'Accept': 'application/json'}})
    .then(res => { if (res.ok) { version += 1; renderHistory([]); } })   // empties the list and shows "No calculations yet"
    .catch(() => {})                                                     // failure: list unchanged
    .then(() => { clearing = false; clearButton.disabled = false; });
```
- No `confirm()` dialog. The PRD does not ask for one, and Playwright auto-dismisses dialogs, which would make `confirm()` return false.
- The `blur()` after a pointer click matters. The calculator's keydown handler deliberately ignores Enter while a button outside `.keypad` has focus (§7.2.1). Without the blur, "click Clear History, type `2+3`, press Enter" would clear the history again instead of calculating. Keyboard activation (Tab to the button, then Enter or Space) keeps the focus and clears the history through the browser's native click.
- On a failed DELETE (non-2xx or network error), the list stays as it is and the button is enabled again. There is no error UI in the panel (out of scope).
- Known limitation, accepted: if a calculation was saved *before* the DELETE but its response arrives *after* the DELETE response, its item is prepended even though the row has been deleted. A reload shows the true state.

**Out of scope for #44.** Clicking a history item to load its result into the display (PRD FR5, optional). Leave `cursor: pointer` in the CSS as it is. A later task may add this through a second event, for example `history:select`, that the calculator IIFE listens for.

**Test impact.** Tests written before #44 that assume an empty panel must be made deterministic by stubbing `GET /api/history` with `page.route(...)` to return `[]`: `tests/test_e2e_layout_extra.py::test_history_hidden_attribute_hides_empty_state` and `tests/acceptance/test_task_42_layout.py::test_browser_19_buttons_visible`. `tests/test_e2e_calculator_extra.py::test_history_panel_untouched_by_calculation` contradicts REQ-005, so replace it with a test that checks the item is prepended.

### 7.3 `static/style.css`
_Original sketch. §7.1.2 (task #42) takes precedence where they differ. For example, the desktop history track is `minmax(0, 1fr)`, not `minmax(280px, 1fr)`._
- Use CSS custom properties for the palette: neutral number keys, an accent colour for operators, a warm colour for AC/DEL, and a strong colour for `=`. Use rounded cards (`border-radius: 16–20px`), soft shadows, and a system font stack.
- `.app` layout:
  - Desktop (`min-width: 768px`): `display: grid; grid-template-columns: minmax(300px, 400px) minmax(280px, 1fr); gap: 24px; max-width: 960px; margin: auto;`.
  - Mobile (the default, mobile first): a single column. History follows the calculator in DOM order, so it naturally appears below.
- `.keypad`: `display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px;`. `.span-2 { grid-column: span 2; }`. Buttons are at least 56px tall, with `font-size` of 1.25rem or more.
- Display: right-aligned. Use `overflow-wrap: anywhere` on the expression, result and history items, so long input never causes horizontal scrolling at 360px.
- History list: `max-height: 420px; overflow-y: auto` on desktop, and a smaller max height on mobile.
- `box-sizing: border-box` globally. Do not use fixed widths larger than 320px.

## 8. Integrations

None. The app makes no external calls and loads no CDN assets, so it works offline.

## 9. Security boundaries

| Concern | Mitigation |
|---|---|
| Code injection | No `eval`/`exec`. A whitelist tokenizer and grammar parser. Length is limited to 100 characters, and recursion is bounded. |
| SQL injection | Parameterised queries only. |
| XSS | History and result text are inserted with `textContent`. Jinja autoescaping stays on, and the template has no user data anyway. |
| CSRF / cross-site writes | There is no auth by design. `POST /api/calculate` requires a JSON content type (`get_json(silent=True)`), and `DELETE` cannot be sent by a plain HTML form. Without CORS headers, other origins cannot make preflighted requests. This is acceptable for a local single-user app. |
| DoS | `MAX_CONTENT_LENGTH = 16 KB` and the 100-character expression limit. History reads are capped at `LIMIT 50`. |
| Exposure | Binds to `127.0.0.1`. `debug=False`, so the Werkzeug debugger and its arbitrary code execution are never enabled. |
| Secrets | None needed. No `SECRET_KEY` is required, because sessions are not used. |

## 10. Deployment architecture (local / staging)

- Local and staging are the same: `python -m venv venv`, activate it, `pip install -r requirements.txt`, then `python app.py`. The app is at http://127.0.0.1:5000/.
- `calculator.db` is created next to `app.py` on first start and is ignored by git.
- Tests: `python -m pytest` from the project root. Running it as `-m` puts the root on `sys.path`, so `import app`, `import calculator` and `import database` work without packaging.
- No production WSGI server is required by the brief. If one were needed later, `create_app()` is compatible with `waitress`/`gunicorn`, but adding one is out of scope.

## 11. Test plan

`tests/test_calculator.py` (pure unit tests, parametrised):
- Operators: `2+3`→`5`, `9-4`→`5`, `6×7`→`42` and `6*7`→`42`, `8÷2`→`4` and `8/2`→`4`.
- Precedence and associativity: `2+3*4`→`14`, `10-4-3`→`3`, `100/10/2`→`5`, `2*3+4*5`→`26`.
- Decimals: `7.5-2.5`→`5`, `.5+.5`→`1`, `5.+1`→`6`, `0.1+0.2`→`0.3`.
- Percent: `50%`→`0.5`, `200*10%`→`20`, `100+10%`→`100.1`.
- Unary minus: `-5+3`→`-2`, `5*-2`→`-10`, `5--2`→`7`.
- Formatting: `4/2`→`2`, `1/3`→`0.3333333333`, `2/3`→`0.6666666667`, `-0*5`→`0`, spaces ignored (` 2 + 2 `→`4`).
- Errors (`pytest.raises(CalculationError, match=...)`):
  - DIV_ZERO for `8/0`, `8÷0`, `1/0.0`, `8/0%`.
  - INVALID for `5/(0)` (brackets are not supported), `""`, `"   "`, `5+`, `5*/2`, `*5`, `1.2.3`, `.`, `abc`, `2^3`, `1e3`, `5%%`, `+5`, a 101-character expression, and a non-string input (`None`, `5`).
- Static check: read `calculator.py` and `app.py` as text and assert that `eval(` and `exec(` do not appear.

#### 11.1 Task #45 decisions (calculator engine unit tests, REQ-007)

`tests/test_calculator.py` already exists (written with task #39) and already covers every FR1 bullet listed above. Task #45 does **not** rewrite it. It adds a few gap tests to the same file and keeps the existing tests and helpers (`_ok`, the section comments) unchanged. `calculator.py` is not changed. If a new test fails, report it as a defect. Do not change the engine or loosen the test.

Tests to add (append each to the matching section of the file):
- **Mixed symbols:** ASCII and UI symbols in one expression, for example `6×2*3÷4/1`→`9` and `2*3×4`→`24`.
- **Doubled operators with the UI symbols:** `5×÷2`, `5÷×2`, `5++2`, `5×%`, `5-*2` → INVALID (the PRD rule "doubled operators" also applies to `×`/`÷`).
- **Formatting:** decimal results that come out whole drop the `.0` (`2.5*2`→`5`, `0.5+0.5`→`1`), short decimals stay exact (`1/8`→`0.125`), and the output never uses exponent notation (`0.1*0.1`→`0.01`). No result has more than 10 digits after the `.`.
- **Length limit counts characters, not bytes:** `"1" + "×1" * 49 + "1"` is 100 characters long (but more than 100 bytes in UTF-8, because `×` is multi-byte) and is accepted with the result `11`. Adding one more character gives INVALID. The limit is checked on the raw string before tokenising, so leading and trailing spaces count (the API trims them first).
- **Division by zero inside a longer expression with precedence:** `2+3×4÷0`→DIV_ZERO and `0÷5`→`0` (zero as a dividend is fine).

All tests are pure unit tests. They do not need a database or the Flask app, so they do not use the `app`/`client` fixtures.

`tests/test_app.py` (Flask test client, fixture `app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db")})`):
- `GET /` returns 200 and the HTML contains the `history-list` and `clear-history` ids and all 19 button labels.
- `POST /api/calculate {"expression": "2+3"}` returns 200 with `{"expression": "2+3", "result": "5"}`. Also test `{"expression":"12×3+4"}`→`"40"`.
- Errors: `8/0` returns 400 "Cannot divide by zero". `5+` returns 400 "Invalid expression". A missing key, `{"expression": 5}`, a non-JSON body and an empty body each return 400 "Invalid expression".
- History is saved on success only: after one success and two errors, `GET /api/history` has length 1.
- Ordering: after posting `1+1`, `2+2` and `3+3`, the history results are `["6","4","2"]`, and each item has the keys `id`, `expression`, `result` and `created_at`.
- `DELETE /api/history` returns `{"success": true}`, and afterwards `GET` returns `[]`.
- Limit: after 55 inserts, `GET` returns 50 items.
- Persistence: app A on file X adds `7*6`. Create a new `create_app` instance B on the same file X, and B's history contains `7*6 = 42`.
- `database.py` unit tests: `init_db` is idempotent when called twice, and `add_entry`, `get_history` and `clear_history` work directly on a tmp path.

Manual UI checklist (README):
- Every button works, including AC, DEL, `=`, `%` and `.`.
- After a result, a digit starts a new expression and an operator continues from the result.
- Errors are shown for `8÷0` and `5+`.
- History updates live, persists after a reload and after a server restart, and Clear History empties it.
- Keyboard input works.
- Layout is side by side at 1280px and stacked with no horizontal scroll at 360px.

## 12. Implementation order

1. `calculator.py` and `tests/test_calculator.py`
2. `database.py` and `app.py`, with `tests/test_app.py`
3. `templates/index.html`, `static/style.css` and `static/script.js`
4. `requirements.txt`, `.gitignore` and `README.md` (install, run, test, manual checklist)
