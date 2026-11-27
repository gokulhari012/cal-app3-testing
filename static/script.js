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

// History panel: loads GET /api/history, prepends new results, Clear History.
(function () {
  var list = document.getElementById('history-list');
  var empty = document.getElementById('history-empty');
  var clearButton = document.getElementById('clear-history');
  if (!list || !empty) {
    return;
  }

  var HISTORY_LIMIT = 50;
  var version = 0;          // bumped on every prepend and every clear
  var loading = false;      // a GET /api/history is running
  var reloadWanted = false; // the list changed while the GET was running
  var clearing = false;     // a DELETE /api/history is running

  function isEntry(item) {
    return !!item && typeof item === 'object'
      && typeof item.expression === 'string' && typeof item.result === 'string';
  }

  function createItem(item) {
    var li = document.createElement('li');
    li.className = 'history-item';
    li.textContent = item.expression + ' = ' + item.result;
    return li;
  }

  function updateEmptyState() {
    empty.hidden = list.children.length > 0;
  }

  function removeAll() {
    while (list.firstChild) {
      list.removeChild(list.firstChild);
    }
  }

  function trim() {
    while (list.children.length > HISTORY_LIMIT) {
      list.removeChild(list.lastElementChild);
    }
  }

  function renderHistory(items) {
    var entries = Array.isArray(items) ? items : [];
    var fragment = document.createDocumentFragment();
    var count = 0;
    for (var i = 0; i < entries.length && count < HISTORY_LIMIT; i += 1) {
      if (isEntry(entries[i])) {
        fragment.appendChild(createItem(entries[i]));
        count += 1;
      }
    }
    removeAll();
    list.appendChild(fragment);
    updateEmptyState();
  }

  function prependHistory(item) {
    if (!isEntry(item)) {
      return;
    }
    list.insertBefore(createItem(item), list.firstChild);
    trim();
    version += 1;
    if (loading) {
      reloadWanted = true;
    }
    updateEmptyState();
  }

  function loadHistory() {
    if (loading) {
      reloadWanted = true;
      return;
    }
    loading = true;
    reloadWanted = false;
    var startVersion = version;

    function done() {
      loading = false;
      if (reloadWanted || version !== startVersion) {
        reloadWanted = false;
        loadHistory();
        return true;
      }
      return false;
    }

    fetch('/api/history', {
      method: 'GET',
      headers: { 'Accept': 'application/json' }
    }).then(function (response) {
      if (!response.ok) {
        // Keep whatever is shown now.
        loading = false;
        return;
      }
      return response.json().then(function (data) {
        if (done()) {
          return;
        }
        if (Array.isArray(data)) {
          renderHistory(data);
        }
      }, function () {
        loading = false;
      });
    }).catch(function () {
      loading = false;
    });
  }

  function clearHistory() {
    if (clearing) {
      return;
    }
    clearing = true;
    if (clearButton) {
      clearButton.disabled = true;
    }

    function finish() {
      clearing = false;
      if (clearButton) {
        clearButton.disabled = false;
      }
    }

    fetch('/api/history', {
      method: 'DELETE',
      headers: { 'Accept': 'application/json' }
    }).then(function (response) {
      if (response.ok) {
        version += 1;
        if (loading) {
          reloadWanted = true;
        }
        renderHistory([]);
      }
      finish();
    }).catch(function () {
      finish();
    });
  }

  document.addEventListener('calculator:calculated', function (event) {
    prependHistory(event && event.detail);
  });

  if (clearButton) {
    clearButton.addEventListener('click', function (event) {
      // Drop focus after a real pointer click so Enter goes to "=" afterwards.
      if (event.detail > 0 && typeof clearButton.blur === 'function') {
        clearButton.blur();
      }
      clearHistory();
    });
  }

  updateEmptyState();
  loadHistory();
})();
