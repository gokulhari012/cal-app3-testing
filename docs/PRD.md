# Student Calculator – Product Requirements Document (PRD)

Source brief: `requirements/brief.md`

## 1. Purpose
A simple, student-friendly web calculator built with Python Flask (backend), HTML/CSS/JavaScript (frontend) and SQLite (history storage). It does basic arithmetic safely (no `eval()`), shows the expression and result, and keeps a calculation history that survives application restarts.

**Target users:** students who need a quick basic calculator in a desktop or mobile browser.

**Out of scope (explicitly excluded by the brief):** login and user management, scientific functions (sin, log, powers, brackets, memory keys and so on), extra APIs beyond what the UI needs, and complex architecture or heavy dependencies.

## 2. Project structure (target)
```
app.py               # Flask app: routes + startup (python app.py -> 127.0.0.1:5000)
calculator.py        # Safe expression evaluator (tokenizer + precedence parser, no eval)
database.py          # SQLite helpers: init, add, list, clear
templates/index.html # Single page UI
static/style.css     # Responsive styles
static/script.js     # Button handling, display, fetch calls, history rendering
tests/test_calculator.py
tests/test_app.py    # API + history persistence tests
requirements.txt     # Flask (+ pytest for tests)
README.md
```

## 3. User workflows
1. **Calculate:** the user opens http://127.0.0.1:5000/ and presses number, decimal and operator buttons. The expression appears in the display. When the user presses `=`, the result appears, and the calculation is added to the top of the history list.
2. **Correct input:** `DEL` removes the last character. `AC` clears the expression and the result.
3. **Error:** the user enters `8÷0` and presses `=`. The display shows "Cannot divide by zero". Nothing is saved to history.
4. **Review history:** the history panel lists past calculations, newest first. It is still there after a page reload or a server restart.
5. **Clear history:** the user presses "Clear History". The list empties, both in the UI and in the database.

## 4. Functional requirements

### FR1 – Safe calculation engine
- Supports `+`, `-`, `*` (UI shows ×), `/` (UI shows ÷), postfix `%` and decimal numbers.
- Operator precedence: `*` and `/` come before `+` and `-`. Operators of equal precedence are evaluated left to right.
- `%` is a postfix operator that divides the number before it by 100 (`50%` = 0.5, `200*10%` = 20).
- A unary minus is allowed at the start of the expression and after an operator (`-5+3` = -2, `5*-2` = -10).
- Numbers may start with a decimal point (`.5`).
- The engine accepts the UI symbols `×` and `÷` as well as `*` and `/`.
- Results are formatted cleanly: whole numbers have no `.0` (`4/2` → `2`), and floating-point noise is rounded away (`0.1+0.2` → `0.3`, max 10 decimal places, trailing zeros stripped).
- Python `eval()`/`exec()` must NOT be used.
- Errors:
  - Division by zero raises an error with the message "Cannot divide by zero".
  - Empty input, invalid characters, malformed numbers (`1.2.3`), a dangling operator (`5+`), or doubled operators (`5*/2`) raise an error with the message "Invalid expression".
  - Expressions longer than 100 characters are rejected as "Invalid expression".

### FR2 – SQLite history storage
- Table `history(id INTEGER PRIMARY KEY AUTOINCREMENT, expression TEXT NOT NULL, result TEXT NOT NULL, created_at TEXT NOT NULL)`.
- The database file defaults to `calculator.db` in the project folder. Tests can override the path through Flask config `DATABASE`.
- The table is created automatically on startup if it does not exist.
- Operations: add an entry, list entries newest first (limit 50), clear all entries.
- Data persists across application restarts.

### FR3 – HTTP endpoints (minimal)
| Method | Path | Behaviour |
|---|---|---|
| GET | `/` | Serves the calculator page (200, HTML). |
| POST | `/api/calculate` | Body `{"expression": "2+3"}`. Success → 200 `{"expression": "2+3", "result": "5"}`, and the entry is saved to history. Error → 400 `{"error": "<message>"}`, and nothing is saved. A missing or non-string expression → 400 "Invalid expression". |
| GET | `/api/history` | 200 `[{"id", "expression", "result", "created_at"}, ...]`, newest first. |
| DELETE | `/api/history` | Deletes all entries → 200 `{"success": true}`. |

### FR4 – Calculator UI
- Buttons: `AC`, `DEL`, `%`, `÷`, `×`, `-`, `+`, `=`, `.`, `0`–`9`. Each button appends its symbol or performs its action.
- The display has two lines: the current expression (top) and the result or error message (bottom).
- `AC` clears the expression and the result. `DEL` removes the last character.
- `=` sends the expression to `/api/calculate` and shows the result or error.
- After a successful `=`, the next typed digit starts a new expression. The next operator continues from the result.
- Keyboard support (nice to have): digits, `+ - * / % .`, Enter/`=`, Backspace, Escape.

### FR5 – History panel
- History is loaded from `/api/history` when the page loads.
- Each item shows `expression = result`. The newest item is at the top.
- A new successful calculation appears at the top straight away, without a page reload.
- An empty state message ("No calculations yet") appears when the list is empty.
- The "Clear History" button calls `DELETE /api/history` and empties the list.
- Optional: clicking a history item loads its result into the display.

### FR6 – Responsive layout and look
- Clean, modern, student-friendly design: large readable buttons, colour-coded operator and action buttons, and a rounded card layout.
- Desktop (≥ 768px wide): calculator on the left, history on the right.
- Mobile (< 768px wide): history stacks below the calculator. There is no horizontal scrolling at 360px width.

## 5. Non-functional requirements
- **Simplicity:** the only runtime dependency is Flask. The only test dependency is pytest. No frontend frameworks and no build step.
- **Run:** `pip install -r requirements.txt` then `python app.py` starts the app at http://127.0.0.1:5000/.
- **Security:** no `eval`. Input is validated with a whitelist tokenizer. SQL uses parameterised queries. History text is inserted into the DOM with `textContent`, never `innerHTML`. Debug mode is off by default.
- **Performance:** each calculation responds in under 200 ms locally.
- **Compatibility:** current Chrome, Firefox, Edge and Safari, on desktop and mobile.

## 6. Database requirements
- A single SQLite table, `history` (see FR2).
- Uses the Python standard library `sqlite3`. No ORM.
- Uses a connection per request or per operation, which is closed after use.

## 7. Security requirements
- No `eval`/`exec`.
- Expressions are limited to 100 characters.
- Only these characters are allowed: digits, `.`, `+ - * / × ÷ %` and spaces.
- Queries are parameterised.
- Untrusted text is rendered with XSS-safe methods.
- There is no authentication (out of scope by design).

## 8. Testing strategy
- **Unit tests (`tests/test_calculator.py`):** each operator, precedence, decimals, percentage, unary minus, result formatting, division by zero, and each invalid input case.
- **API/integration tests (`tests/test_app.py`)** use Flask's test client and a temporary database:
  - `/` returns 200.
  - calculate success and error responses.
  - history is saved on success only.
  - history is ordered newest first.
  - DELETE clears the history.
  - **persistence:** create the app, add an entry, create a new app instance on the same DB file, and the entry is still there.
- Run with `python -m pytest`.
- Manual UI check: every button, the history, Clear History, and the responsive layout at 360px and 1280px.

## 9. Feature list and acceptance summary
| # | Feature | Key acceptance |
|---|---|---|
| 1 | Safe evaluator | `2+3*4`→`14`, `7.5-2.5`→`5`, `50%`→`0.5`, `0.1+0.2`→`0.3`, `8/0`→"Cannot divide by zero", `5+`→"Invalid expression"; no `eval` in the code |
| 2 | SQLite history | Entries survive a restart, are listed newest first, and can be cleared |
| 3 | Endpoints | The 4 endpoints above behave as specified |
| 4 | Calculator UI | All 19 buttons work, and the display shows the expression and the result |
| 5 | History panel | Loads on start, newest first, updates live, Clear History works |
| 6 | Responsive | Side-by-side at ≥768px, stacked below 768px |
| 7 | Deliverables | requirements.txt, README, and tests passing |
