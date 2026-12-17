# Starter screen checks

Backend:

```sh
python3 -m unittest control_plane.test_starter_setup -q
```

The tests use synthetic owners and device credentials. They cover candidate preview versus assignment, owner/CSRF isolation, runtime checks, stale assignments and previews, retries, app identity, archived candidates, native PIN preservation, expired switch delivery on reconnect, later owner commands, displayed-versus-queued readiness, metrics and removal.

Browser checks use the real owner gallery and sandboxed `/portal/apps/content` responses. Complete Dinosaur Breakfast’s three rounds and Counting Garden’s five gardens, select an art palette, and edit/check a Today Board item. The preview is an opaque origin: saving there must fail gracefully. Persistent saves are a native tablet check, never a preview claim. A gallery loads no app iframes; only the selected preview is resident.

## Opt-in native checks

`StarterRuntimeTest.java` is an instrumentation fixture for a separate application ID, `com.vibedash.runtime.p1test`. It must never target the household application or assign sample content to a household device during unattended checks.

Follow the temporary-copy procedure in [managed app tests](../managed-apps/README.md). Keep namespace `com.vibedash.runtime`, use application ID `com.vibedash.runtime.p1test`, enable the legacy Android test runner/base libraries, and copy this Java fixture to the temporary project's `app/src/androidTest/java/com/vibedash/runtime/`. Build and install both debug and test APKs. No production source or global Android trust store needs changing.

For a loopback bench, generate a temporary localhost TLS certificate and trust it **only in that temporary debug app**. `bench.py <temporary-folder>` binds HTTPS on `127.0.0.1:8768` and uses `<temporary-folder>/bench.sqlite3`, `localhost.crt` and `localhost.key`. It deliberately supplies a synthetic owner for this private fixture; never expose it on a public interface or deploy it as a registry. Use ADB reverse `tcp:443 tcp:8768` and registry origin `https://localhost` (the runtime only accepts HTTPS display URLs on the default port).

Pair the isolated device into that synthetic database, report its capabilities, and use the actual owner preview/Show flow to assign a starter. Wait for its matching displayed heartbeat. Do not assign directly from a search snippet or bypass the app assignment API checks.

```sh
adb -s TEST_SERIAL shell am instrument -w \
  -e starter art -e stage exercise \
  com.vibedash.runtime.p1test.test/android.test.InstrumentationTestRunner
```

Repeat for `arcade`, `counting`, `art` and `today`. The fixture finds the managed WebView, verifies its isolated origin and uses actual Android pointer events for game/checklist/palette controls. Today Board’s sample focus text is supplied through its input handler. Exercise saves a meaningful state; `stage restore` verifies it after reopening. Force-stop/restart the isolated test app before restore. Remove the **test** reverse mapping for the offline restore check, then restore it before the next assignment. Losing access to the bench verifies cached reopening without the registry; it is not a claim that the physical Wi-Fi radio was disabled.

The instrumentation runner can end the target activity when it finishes. Explicitly open the test app before expecting another foreground poll. On completion, remove only the isolated test packages and reverse mapping, stop the local bench and return to the original Wonderframed app. Never unpair, clear data from or reinstall the household package to make a smoke test pass.
