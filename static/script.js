'use strict';
// Student Calculator - client script: keypad, keyboard input and the = request.
// Server text is only ever written with textContent.

(function () {
  var expressionEl = document.getElementById('expression');
  var resultEl = document.getElementById('result');
  var keypad = document.querySelector('.keypad');
  if (!expressionEl || !resultEl || !keypad) {
    return;
  }

  var MAX_LENGTH = 100;
  var DIGITS = '0123456789.';
  var OPERATORS = '+-×÷%';
  var KEY_MAP = { '*': '×', '/': '÷', '+': '+', '-': '-', '%': '%' };

  var expression = '';
  var justEvaluated = false;
  var lastResult = null;
  var editSeq = 0;      // bumped on every edit of the expression
  var inFlightSeq = 0;  // editSeq of the request currently running (0 = none)

  function showResult(text, isError) {
    resultEl.textContent = text;
    if (isError) {
      resultEl.classList.add('error');
    } else {
      resultEl.classList.remove('error');
    }
  }

  function render() {
    expressionEl.textContent = expression;
    showResult(expression === '' ? '0' : '', false);
  }

  function append(text) {
    if (expression.length + text.length > MAX_LENGTH) {
      return;
    }
    expression += text;
    justEvaluated = false;
    editSeq += 1;
    render();
  }

  function inputDigit(value) {
    if (justEvaluated) {
      expression = '';
    }
    append(value);
  }

  function inputOperator(value) {
    if (justEvaluated && lastResult !== null) {
      expression = lastResult;
    }
    append(value);
  }

  function clearAll() {
    expression = '';
    justEvaluated = false;
    lastResult = null;
    editSeq += 1;
    render();
  }

  function deleteLast() {
    if (expression === '') {
      justEvaluated = false;
      render();
      return;
    }
    expression = expression.slice(0, -1);
    justEvaluated = false;
    editSeq += 1;
    render();
  }

  function notifyCalculated(expr, result) {
    var event;
    try {
      event = new CustomEvent('calculator:calculated', {
        detail: { expression: expr, result: result }
      });
    } catch (err) {
      return;
    }
    document.dispatchEvent(event);
  }

  function calculate() {
    var sentSeq = editSeq;
    var sent = expression;
    inFlightSeq = sentSeq;

    function finish() {
      if (inFlightSeq === sentSeq) {
        inFlightSeq = 0;
      }
    }

    fetch('/api/calculate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ expression: sent })
    }).then(function (response) {
      return response.json().catch(function () {
        return null;
      }).then(function (data) {
        finish();
        var unchanged = editSeq === sentSeq;
        if (response.ok && data && typeof data.result === 'string') {
          var expr = typeof data.expression === 'string' ? data.expression : sent;
          notifyCalculated(expr, data.result);
          if (unchanged) {
            expression = expr;
            lastResult = data.result;
            justEvaluated = true;
            expressionEl.textContent = expression;
            showResult(data.result, false);
          }
          return;
        }
        if (unchanged) {
          var message = data && typeof data.error === 'string' && data.error
            ? data.error : 'Something went wrong';
          showResult(message, true);
        }
      });
    }).catch(function () {
      finish();
      if (editSeq === sentSeq) {
        showResult('Network error', true);
      }
    });
  }

  function equals() {
    if (expression === '' || justEvaluated) {
      return;
    }
    if (inFlightSeq !== 0 && inFlightSeq === editSeq) {
      return;
    }
    calculate();
  }

  function handleInput(value) {
    if (DIGITS.indexOf(value) !== -1) {
      inputDigit(value);
    } else if (OPERATORS.indexOf(value) !== -1) {
      inputOperator(value);
    }
  }

  function handleAction(action) {
    if (action === 'clear') {
      clearAll();
    } else if (action === 'delete') {
      deleteLast();
    } else if (action === 'equals') {
      equals();
    }
  }

  keypad.addEventListener('click', function (event) {
    var button = event.target && event.target.closest ? event.target.closest('button') : null;
    if (!button || !keypad.contains(button)) {
      return;
    }
    var action = button.dataset.action;
    var value = button.dataset.value;
    if (action) {
      handleAction(action);
    } else if (value && value.length === 1) {
      handleInput(value);
    }
    // Drop focus after a real pointer click so Enter goes to "=" and not to this key.
    if (event.detail > 0 && typeof button.blur === 'function') {
      button.blur();
    }
  });

  function isFormField(el) {
    if (!el || !el.tagName) {
      return false;
    }
    var tag = el.tagName.toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable;
  }

  function focusOnControlOutsideKeypad(el) {
    if (!el || !el.tagName) {
      return false;
    }
    var tag = el.tagName.toLowerCase();
    return (tag === 'button' || tag === 'a') && !keypad.contains(el);
  }

  document.addEventListener('keydown', function (event) {
    if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing) {
      return;
    }
    var active = document.activeElement;
    if (isFormField(active)) {
      return;
    }
    var key = event.key;
    if (typeof key !== 'string' || key === ' ') {
      return;
    }
    if ((key === 'Enter' || key === 'Escape') && focusOnControlOutsideKeypad(active)) {
      return;
    }

    if (key.length === 1 && DIGITS.indexOf(key) !== -1) {
      event.preventDefault();
      inputDigit(key);
    } else if (Object.prototype.hasOwnProperty.call(KEY_MAP, key)) {
      event.preventDefault();
      inputOperator(KEY_MAP[key]);
    } else if (key === 'Enter' || key === '=') {
      event.preventDefault();
      equals();
    } else if (key === 'Backspace') {
      event.preventDefault();
      deleteLast();
    } else if (key === 'Escape') {
      event.preventDefault();
      clearAll();
    }
  });
})();
