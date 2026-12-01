// Checks for gateway_page.js: which requests get the "Starting…" page, and that the page is well formed.
// Plain asserts: node test_gateway_page.js
const assert = require('assert');
const { isPageLoad, startingPage } = require('./gateway_page');

const req = (method, headers) => ({ method, headers });
const HTML = 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8';

// A person opening or reloading the app in a tab gets the page.
assert.strictEqual(isPageLoad(req('GET', { 'sec-fetch-dest': 'document', accept: HTML })), true);

// Everything Streamlit itself requests must be proxied as before, never answered with the page.
for (const dest of ['empty', 'script', 'style', 'image', 'font', 'iframe', 'worker', 'serviceworker', 'manifest']) {
  assert.strictEqual(isPageLoad(req('GET', { 'sec-fetch-dest': dest, accept: '*/*' })), false, dest);
}
// A document that is not asking for HTML, and non-GET requests, are not page loads.
assert.strictEqual(isPageLoad(req('GET', { 'sec-fetch-dest': 'document', accept: 'application/json' })), false);
assert.strictEqual(isPageLoad(req('POST', { 'sec-fetch-dest': 'document', accept: HTML })), false);
assert.strictEqual(isPageLoad(req('HEAD', { 'sec-fetch-dest': 'document', accept: HTML })), false);
// No Sec-Fetch-Dest (curl, scripts, health checks) behaves exactly as before: it waits and is proxied.
assert.strictEqual(isPageLoad(req('GET', { accept: HTML })), false);
assert.strictEqual(isPageLoad(req('GET', {})), false);

// The page: reloads to the path that was asked for, escaped safely.
const page = startingPage('/EDI_Analyzer?x=1');
assert.ok(page.startsWith('<!doctype html>'));
assert.ok(page.includes('var target = "/EDI_Analyzer?x=1";'));
assert.ok(page.includes('/__gateway/ready'));
const hostile = startingPage('/a</script><script>alert(1)//');
assert.ok(!hostile.includes('</script><script>alert(1)'), 'a hostile path must not break out of the script');
assert.ok(startingPage('').includes('var target = "/";'));
assert.ok(startingPage(undefined).includes('var target = "/";'));

console.log('ALL PASSED');
