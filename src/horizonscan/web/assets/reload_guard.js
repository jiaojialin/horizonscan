// Reload a page that was loaded from an older version of the app.
//
// A Dash page keeps the list of callbacks it loaded with. After the server restarts on newer code, the page's
// updates name callbacks that no longer exist and fail on every refresh. Every server response carries
// X-HorizonScan-Build (a hash of the callback list); the first one this page sees is its own version. When a later
// response carries a different one, the page reloads, once per version (sessionStorage), so it can never loop.
(function () {
  if (!window.fetch || window.__hsReloadGuard) { return; }
  window.__hsReloadGuard = true;
  var HEADER = 'X-HorizonScan-Build';
  var mine = null;
  var original = window.fetch;
  window.fetch = function () {
    return original.apply(this, arguments).then(function (response) {
      try {
        var build = response.headers && response.headers.get(HEADER);
        if (build) {
          if (mine === null) {
            mine = build;
          } else if (build !== mine) {
            var key = 'horizonscan-reloaded-for';
            var done = null;
            try { done = sessionStorage.getItem(key); } catch (e) {}
            if (done !== build) {
              try { sessionStorage.setItem(key, build); } catch (e) {}
              window.location.reload();
            }
          }
        }
      } catch (e) {}
      return response;
    });
  };
})();
