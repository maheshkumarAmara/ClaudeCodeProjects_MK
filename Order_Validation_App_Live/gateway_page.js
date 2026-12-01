/**
 * gateway_page.js
 *
 * The "Starting…" page the gateway shows while the app is not running yet, and the rule for when to show it.
 * Kept apart from gateway.js (which starts a server the moment it is loaded) so it can be tested on its own.
 */

/**
 * True for a person opening the app in a browser tab, false for everything else.
 *
 * Browsers label every request with Sec-Fetch-Dest. It is "document" only for a top-level page load; Streamlit's own
 * requests (scripts, styles, its API, fonts) carry other values, and a WebSocket is handled by the gateway's separate
 * upgrade path. A request with no label (curl, a script, a health check) is not a page load, so it behaves as before:
 * it waits for the app and is proxied.
 */
function isPageLoad(req) {
  const dest = req.headers['sec-fetch-dest'];
  const accept = String(req.headers['accept'] || '');
  return req.method === 'GET' && dest === 'document' && accept.includes('text/html');
}

/**
 * The page itself. It asks /__gateway/ready every second and reloads when the app answers, so the person sees a
 * short "Starting…" page and then the app, with no click. If the app does not come up it says so and offers a retry.
 */
function startingPage(path) {
  // The path comes from the request, so it is untrusted. JSON.stringify leaves "</script>" intact, which would close
  // the inline script and let the URL inject markup; escape "<" (and the two characters JavaScript treats as line ends).
  const target = JSON.stringify(path || '/')
    .replace(/</g, '\\u003c')
    .replace(/\u2028/g, '\\u2028')
    .replace(/\u2029/g, '\\u2029');
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Starting… · Rubrik</title>
<style>
  html, body { height: 100%; margin: 0; background: #0b1624; color: #e8f4fc;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  main { min-height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 1rem;
    text-align: center; padding: 0 1.5rem; }
  .spinner { width: 2.6rem; height: 2.6rem; border-radius: 50%; border: 4px solid rgba(125,211,252,0.25);
    border-top-color: #7dd3fc; animation: spin 0.9s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spinner { animation-duration: 3s; } }
  h1 { font-size: 1.4rem; margin: 0; }
  p { margin: 0; color: #9db9cc; max-width: 30rem; line-height: 1.5; }
  button { margin-top: 0.4rem; padding: 0.55rem 1.1rem; border-radius: 8px; border: 1px solid #7dd3fc;
    background: transparent; color: #e8f4fc; font-size: 1rem; cursor: pointer; }
  [hidden] { display: none; }
</style></head>
<body><main>
  <div class="spinner" id="spin" role="status" aria-label="Starting"></div>
  <h1 id="title">Starting the app…</h1>
  <p id="msg">It was idle, so it is starting now. This takes a few seconds and the page opens by itself.</p>
  <button id="retry" hidden onclick="location.reload()">Try again</button>
</main>
<script>
  var target = ${target};
  var started = Date.now();
  function check() {
    fetch('/__gateway/ready', { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (s) {
        if (s.ready) { location.replace(target); return; }
        if (s.failed || Date.now() - started > 60000) { fail(s.error); return; }
        setTimeout(check, 1000);
      })
      .catch(function () {
        if (Date.now() - started > 60000) { fail(); } else { setTimeout(check, 1500); }
      });
  }
  function fail(why) {
    document.getElementById('spin').hidden = true;
    document.getElementById('title').textContent = 'The app did not start';
    document.getElementById('msg').textContent = (why ? why + ' ' : '') +
      'Check logs/app.log and logs/gateway.log in the project folder, then try again.';
    document.getElementById('retry').hidden = false;
  }
  check();
</script></body></html>`;
}

module.exports = { isPageLoad, startingPage };
