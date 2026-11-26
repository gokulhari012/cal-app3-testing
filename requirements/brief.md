Create a simple Student Calculator web application using **Python Flask, HTML, CSS, and JavaScript**.

### Requirements

1. Create a clean, modern, student-friendly calculator UI.
2. Support basic operations:
   - Addition (+)
   - Subtraction (-)
   - Multiplication (×)
   - Division (÷)
   - Percentage (%)
   - Decimal numbers
3. Include calculator buttons: AC, DEL, numbers (0–9), operators, and =.
4. Display the entered expression and calculation result.
5. Maintain calculation history in the UI.
6. Show the latest calculations first.
7. Store calculation history in a simple SQLite database so it remains available after restarting the application.
8. Provide a Clear History button.
9. Handle basic errors such as division by zero and invalid input.
10. Make the UI responsive for desktop and mobile.

### Technical Requirements

- Use Python Flask for the backend.
- Use HTML, CSS, and JavaScript for the frontend.
- Use SQLite for calculation history.
- Keep the project structure simple.
- Avoid unnecessary dependencies and complicated architecture.
- Do not use Python eval() directly for calculations; use a safe calculation method.

### Expected UI

Display the calculator on the left and calculation history on the right. On mobile, show history below the calculator.

### Deliverables

- Complete working source code.
- requirements.txt.
- Simple README.md with installation and execution instructions.
- Basic testing to verify calculator operations and history storage.

The application should run using:

```bash
pip install -r requirements.txt
python app.py
```

Access it at http://127.0.0.1:5000/.

**Important:** Keep this project very simple. Do not add login, user management, scientific calculator features, APIs beyond what is necessary, or complex architecture. Ensure all buttons and history features work correctly.
