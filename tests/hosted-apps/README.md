# Hosted-app browser checks

Run from the repository root with Python 3.10+, Node.js 22+, and current Chrome. Install the pinned browser driver outside the repository:

```sh
npm install --prefix /tmp/wonderframed-hosted-test playwright@1.66.0
NODE_PATH=/tmp/wonderframed-hosted-test/node_modules node tests/hosted-apps/browser.cjs
```

Set `CHROME_BIN` to the Chrome executable on other platforms. The macOS default is `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`. Fixtures run the actual gateway response code; they do not need production credentials or a server. Default checks intercept every network request and assert that forbidden requests never leave the browser.

For an optional live, read-only MBTA CORS check:

```sh
LIVE_PUBLIC_API_TEST=1 NODE_PATH=/tmp/wonderframed-hosted-test/node_modules node tests/hosted-apps/browser.cjs
```

Run the backend and integration checks:

```sh
python3 -m unittest control_plane.test_hosted control_plane.test_interactive control_plane.test_launcher control_plane.test_registry control_plane.test_mcp control_plane.test_assistant_oauth control_plane.test_household -q
```

These browser checks do not establish Android WebView compatibility or physical 2GB viability. On the intended tablet, verify launch, changing data, touch, a complete task, network outage/recovery, Home/reopen, and a failed update retaining the working screen. Keep the previous version available for rollback.
