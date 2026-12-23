# Wonderframed

Wonderframed turns an Android tablet into a shared household display. Ask your assistant to build a family schedule, turn a favorite photo into a living portrait, or make a game for the kids. Review the result on your phone, then put it on the frame. Anyone at home can switch screens with a tap.

[Connect with ChatGPT](https://chatgpt.com/plugins/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6) · [Try the family board](https://vibedash-phi.vercel.app/demos/family-dashboard.html) · [Play Dinosaur Breakfast](https://vibedash-phi.vercel.app/demos/family-arcade.html) · [See a living portrait](https://vibedash-phi.vercel.app/demos/living-portrait.html)

## Set up a tablet

**Android 11 or newer** · Wi-Fi · A phone for pairing

Copy this message into the assistant you want to use with your frame. It can guide you from a phone or install the app directly if it has access to your tablet.

> Help me install Wonderframed on my Android tablet and connect it to you. Follow the setup instructions at https://github.com/broche-1/vibedash#install-with-an-agent. Check what’s already installed, use the latest signed release and preserve any existing pairing and saved apps. Do the steps you can, then walk me through any taps or sign-ins I need to do. Finish by telling me the tablet’s name, whether it’s online and what’s showing. Wait for me to request a dashboard before publishing anything.

**Already paired?** Open Wonderframed and use **Settings → Check for updates**. To connect another person, [invite them](#share-the-frame). To build something, skip to [your first screen](#your-first-screen).

## Install with an agent

These steps are for the assistant handling a household installation. Use the released Android app and the hosted portal. Building from source and running a registry are [developer tasks](#build-and-run).

### 1. Check the tablet

Identify the intended tablet and Android version. If you can inspect the device, do that before asking the owner. Android 11 (API 30) is the minimum. For private interactive apps, check that the active Android System WebView is version 120 or newer. Update WebView through the tablet’s supported channel if needed.

If Wonderframed is already installed, open it and check its pairing and update status. Preserve the installation, account, PIN and saved content. If it opens, skip installation and continue with [Connect the assistant](#3-connect-the-assistant). **Never uninstall, clear app data or unpair to fix an installation error.**

### 2. Install and open Wonderframed

**With a phone or chat-only assistant**, give the owner the [official Android download page](https://github.com/broche-1/vibedash/releases/latest) to open on the **tablet**. Under **Assets**, download `vibedash-android.apk`, open it and tap **Install**, then **Open**. If Android asks, allow installation from the browser or Files app used for this download. The owner can turn that permission off afterward. Respect device management restrictions.

**With authorized USB access**, use Android Platform Tools on the connected computer. Have the owner approve the USB debugging prompt on the intended tablet. Select the correct serial from `adb devices -l` before running device commands.

```sh
adb devices -l
SERIAL='replace-with-tablet-serial'
adb -s "$SERIAL" shell getprop ro.build.version.sdk
adb -s "$SERIAL" shell dumpsys webviewupdate
adb -s "$SERIAL" shell pm path com.vibedash.runtime
```

For a fresh install, read the [latest release metadata](https://api.github.com/repos/broche-1/vibedash/releases/latest). Download the `vibedash-android.apk` asset using its `browser_download_url`. Compare the file’s SHA-256 with that asset’s `digest` before installing. Stop if the download or digest cannot be verified. On macOS, use `shasum -a 256 vibedash-android.apk` to compute the digest. Once verified, run these commands from the download directory.

```sh
adb -s "$SERIAL" install vibedash-android.apk
adb -s "$SERIAL" shell am start -n com.vibedash.runtime/.MainActivity
```

Confirm that Wonderframed opens. If it shows a pairing code, continue on the owner’s phone. If it shows Home or an existing screen, keep that pairing.

### 3. Connect the assistant

1. **Owner** — For a new tablet, scan the pairing QR code with your phone or enter the code in the [household portal](https://vibedash-registry.onrender.com/portal). It works once and expires after ten minutes. For a paired tablet, open the portal without requesting a new code.
2. **Owner** — Sign in with Google or use a username and password. Store your password in a password manager because password recovery is unavailable during the pilot. Choose a room name for a new tablet (or enter a custom name), or select your existing one. The phone supplies its timezone; approximate location is optional. Review the tablet name and pair it. Choose a starter, try its preview, then press **Show on tablet**. Once the tablet confirms it is showing, optionally choose your assistant and follow the connection instructions. Review its access request before approving. Enter credentials only in the sign-in flow.
3. **Assistant** — Use the authorized connection to call `get_tablet` or `GET /v1/agent/device` and refresh capabilities. Confirm the expected tablet name, online status and reported screen or Home. If you lack a compatible connector, tell the owner which step remains. An installed app and an approved sign-in alone do not confirm a working connection.

### Your first screen

Once connected, try this request with your tablet’s name.

> Make a morning board for the kitchen tablet. Show today’s date, a school-day checklist and a big button to reset it tomorrow. Let me preview it first.

After you approve the board and see it on the tablet, ask your assistant to enable Home. Check off an item, return Home and reopen the board to test whether it saves progress.

### Share the frame

Up to eight people can manage one tablet from separate accounts. Ask your connected assistant to invite someone, or use **Access & removal → Household members & access** in the portal. Share the private link directly. It expires in 24 hours and works once. The recipient signs in, selects **Join tablet with this account**, then connects their own assistant.

**Every member has full management access**, including PIN changes, invitations and member removal. Removing a member revokes their linked assistant access. Unpairing disconnects the entire household and can erase local saves. Use an invitation to add another person.

### Use Home and manage screens

| What you want | How it works |
| --- | --- |
| Choose a screen | Home opens at startup when enabled and holds up to 32 tiles. Unlocked tiles can show local previews after opening. **Portal QR** opens a code you can scan with your phone. |
| Switch remotely | Ask “Show the family board on the kitchen tablet” or “Return the kitchen tablet to Home.” Requests expire after 60 seconds. |
| Protect a tile | Choose a six-digit tablet PIN. Protected tiles show a lock and require entry on the tablet, even after a remote request. The PIN controls access inside Wonderframed only. Use the native keypad and keep the PIN out of app code. |
| Rename the tablet | Ask “Rename Tab A8 to Kitchen Frame” or use **Settings & help → Tablet settings → Rename tablet**. Everyone sees the new name. Pairing and content stay in place. |
| Update a board | Ask your assistant to revise the existing app. On 0.3.6 and newer, the open tile picks up a new release on sync. Games wait for a minute without touch. Other tiles stay in the library. |

A **new release** changes the app or its content. **Auto-refresh** periodically reloads a hosted page while Wonderframed is open. Reloading a static snapshot cannot fetch new source data. See [Keep dashboard data fresh](public/agent-guide.md#keep-dashboard-data-fresh).

## Deploy from an agent

Read the [agent guide](public/agent-guide.md) or its [hosted copy](https://vibedash-phi.vercel.app/agent-guide) before building. Use the registry origin and tablet-scoped credential from the connection. Keep credentials out of prompts, app code and logs.

**Connection guides** · [Assistant authentication](public/assistant-auth.md) · [ChatGPT and Dots](public/chatgpt-connection.md) · [Claude and Duet](public/claude-connection.md) · [Public plugin review status](docs/public-plugin-submission.md)

### Choose a delivery method

| Content | API | What to expect |
| --- | --- | --- |
| Checklist, game or other self-contained app | [Managed app](docs/managed-apps.md) via `POST /v1/agent/apps` | Preview first. Inline JavaScript and local saves work on the tablet. No network access. Reopens offline after verified download. |
| Board using approved public APIs | [Connected app](docs/hosted-apps.md) via the same route with `delivery: "hosted"` | Preview first. Requires a configured app host and approved origins. No persistent saves or offline reopening. |
| Static HTML snapshot | `POST /v1/agent/publish` | Publishes and assigns immediately. Inline styles and embedded images only. No scripts or external assets. |
| Private photo or silent video loop | `PUT /v1/agent/media/{id}` | Upload assigns immediately. JPEG, PNG, WebP or MP4 up to 24 MiB. Cached files can reopen offline. |
| Existing website | `POST /v1/agent/deployments` | Supply the final standalone HTTPS URL. Avoid editor, preview and assistant share links. Test redirects, sign-in and touch on the tablet. |

### Preview, assign and verify an app

1. **Identify the tablet.** Read `GET /v1/agent/device` and `GET /v1/agent/capabilities`. Match the name and ID, then check the installed runtime and WebView. Refresh discovery after updates, before configuration and before reporting a missing feature. The server’s `capabilities_version` changes independently of Android.
2. **Upload a candidate.** Send `id`, `app_id`, `title` and `html` to `POST /v1/agent/apps`. Generate IDs as 32 lowercase hexadecimal characters. Give each release a new ID and keep the same `app_id` for updates so the tile and local saves carry over. Managed HTML is limited to 1 MiB in a 2 MiB JSON body.
3. **Review the preview.** Open the returned `preview_url` with the owner. Uploading a candidate leaves the display alone. Confirm the named tablet and what the release replaces. Test persistent storage on the tablet because the preview cannot save progress.
4. **Assign the approved release.** Recheck the current assignment. Send a fresh deployment `id` and the reviewed `current_id` (or explicit `null`) to `POST /v1/agent/apps/{release_id}/assign`. If the assignment changed, review it again. On a timeout, retry with the original IDs and payload.
5. **Verify the screen.** Poll `GET /v1/agent/deployments/{id}`, then compare the online tablet’s `health.displayed.id` with the deployment ID. With Home enabled, assigning an inactive tile updates the library. Open it locally or switch remotely when requested. Complete a real task on the device before reporting that the app works.

See [registry examples](docs/registry-operations.md#publish-from-a-test-registry) for shell commands and [runtime compatibility](public/agent-guide.md#check-runtime-compatibility-before-publishing) for WebView checks.

For source retrieval, version management and recording device checks, see [Manage app releases](docs/registry-operations.md#manage-app-releases).

### Configure a connected tablet

Read the latest settings before writing. Use the following routes on the connected registry.

| Task | Request and guardrail |
| --- | --- |
| [Rename](public/agent-guide.md#rename-a-tablet) | `POST /v1/agent/household` with `action: "rename"`, `device_id`, `current_name` and `new_name`. The device endpoint is read-only. |
| [Invite a member](public/agent-guide.md#share-a-tablet-with-another-household-member) | Check `GET /v1/agent/household`. After explicit approval of full access, post `action: "invite"`, `member_name` and `confirm_full_access: true` to the same route. Give the private link to the requesting member. |
| [Configure Home](public/agent-guide.md#configure-the-family-launcher-through-an-agent) | Read `GET /v1/agent/launcher`. Include its latest `revision` in every launcher write. Preserve existing PINs unless the owner explicitly requests a change. |
| Switch screens | Check `runtime.remote_switch_v1`. Post `action: "switch"`, `revision` and a visible tile ID or `"home"` as `target` to `/v1/agent/launcher`. Confirm the displayed deployment or a fresh `health.surface.mode` of `home`. |
| [Report a limitation](public/agent-guide.md#send-product-feedback-to-wonderframed) | Refresh capabilities first. Show the proposed report to the owner and obtain approval before `POST /v1/agent/feedback`. Reports appear in the portal’s **Agent feedback** inbox. |

## Troubleshooting and recovery

The tablet checks in when Wonderframed opens, then waits 15 seconds between foreground polls. The registry marks a tablet offline after 60 seconds without a heartbeat. An offline display report describes the last known screen.

- **Still pending?** Check connectivity, `health.last_seen` and the tile’s readiness. A tile waiting on Home may simply need to be opened.
- **Active but blank or broken?** An external page can render while its inner app fails. Check the actual WebView version, final URL and required API calls. Updating Wonderframed does not update WebView.
- **Still seeing the previous version?** A failed update can leave the last working screen visible. Inspect `failure_reason` and [deployment observations](docs/agent-observability.md) before retrying.

### Review and restore releases

Use **Recovery** in the portal or read `GET /v1/agent/deployments` for the last 25 deployments. To restore a previously active release, send `POST /v1/agent/rollback` with a fresh `id`, the earlier `target_id` and the reviewed `current_id`. Verify the new deployment and displayed screen. For external sites, rollback restores the URL. The host must still serve the earlier content there.

## Build and run

The [Android app](app/src/main/kotlin/com/vibedash/runtime/) runs the display. The [Python registry](control_plane/registry.py) stores pairing, household access and releases in SQLite and serves the portal and agent API. [Vercel](vercel.json) serves the public site, guides and optional agent relay.

Use JDK 17, Gradle 8.11.1, Android SDK Platform 36 and Build-Tools 35.0.0. Set `ANDROID_HOME` or configure the SDK in Android Studio. Use an emulator or a dedicated test tablet to avoid disturbing an existing signed installation.

```sh
gradle :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Open Wonderframed. Without a registry configuration, the debug build opens Wikipedia’s Calendar article. Check scrolling, rotation and touch. To test pairing and delivery, follow [Pair a debug tablet](docs/registry-operations.md#pair-a-debug-tablet) or [Customer pilot setup](docs/registry-operations.md#customer-pilot-setup).

### Run the checks

```sh
python3 -m unittest discover -s control_plane -t . -q
node --test api/agent-relay.test.mjs
gradle :app:testDebugUnitTest :app:assembleDebug :app:lintDebug
```

Additional fixtures cover [Home and PINs](tests/launcher/README.md), [managed apps](tests/managed-apps/README.md), [connected apps](tests/hosted-apps/README.md) and [feedback](tests/agent-feedback/README.md).

### Physical tablet checks

Record the Android build and active WebView with `adb shell dumpsys webviewupdate`. Test touch, rotation, sleep prevention, a failed update, offline reopening, save recovery and a full task on the target device. Check restart and power recovery separately. **2 GB RAM remains an unverified engineering target.** Follow the [memory qualification plan](docs/memory-efficiency.md) for runtime, launcher and media changes.

### Prototype APK updates

Use the [signed release procedure](docs/android-prototype-updates.md) to update the Android runtime. Dashboard changes use the registry and require no new APK. Keep the existing signing key and application ID for in-place upgrades.
