// Escape closes the cited-chunk pop-up on the Evaluation page, the same way its Close button does: by clicking
// that button, so the page's own callback hides the pop-up and nothing else needs to know about the key.
(function () {
  if (window.__hsChunkEscape) { return; }
  window.__hsChunkEscape = true;
  // Capture phase: runs before any component on the page can stop the key from bubbling up.
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') { return; }
    var popup = document.getElementById('ev-chunk');
    if (!popup || popup.style.display === 'none') { return; }
    var close = document.getElementById('ev-chunk-close');
    if (close) { close.click(); }
  }, true);
})();
