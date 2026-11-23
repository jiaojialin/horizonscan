// Close a single-choice dropdown when the person clicks the option that is already chosen.
//
// Dash 4's dcc.Dropdown draws each option as a hidden radio input and closes its menu from the input's change
// event. A browser fires no change event for a click on a radio that is already checked, so picking the current
// topic again left the menu open. Here a click on the checked radio of an open dropdown sends Escape, which the
// menu already handles: it closes and focus returns to the dropdown. Multi-choice dropdowns use checkboxes and
// are left alone (a click there unchecks the option, as it should).
(function () {
  if (window.__hsDropdownReselect) { return; }
  window.__hsDropdownReselect = true;
  document.addEventListener('click', function (event) {
    var target = event.target;
    var option = target && target.closest && target.closest('.dash-dropdown-option');
    if (!option) { return; }
    var input = option.querySelector('input[type="radio"]');
    if (!input || !input.checked || input.disabled) { return; }
    var from = document.activeElement || document.body;
    window.setTimeout(function () {
      from.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', keyCode: 27,
                                                        bubbles: true, cancelable: true}));
    }, 0);
  }, true);
})();
