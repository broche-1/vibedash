# Published connector verification — December 23, 2026

## Result

The published Wonderframed 0.2.1 connector completed installation and OAuth authorization in a newly created ChatGPT Free account, then supported an approved managed-app upload, preview, assignment and remote open on a physical household tablet. The owner completed the touch and save/reopen task successfully.

Public listing: https://chatgpt.com/plugins/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6

## Observed checks

- Published version 0.2.1 and verified the signed-out listing and fresh-account connection flow.
- An initial ChatGPT tab repeatedly failed Connect with “Couldn’t load plugin details.” Directory-search Connect and a newly opened listing tab both reached OAuth successfully. The exact underlying ChatGPT failure was not established.
- Initial first tablet authorization supported status, capabilities, launcher, library and source reads.
- Switching Wonderframed Google accounts exposed missing account selection. PR #28 added `prompt=select_account`; 132 local backend tests and both CI workflows passed. Render deployed merged commit `9da39ac698df81fdafac4f5696352d7cc25e3196`, and the live Google chooser displayed “Use another account.”
- Added a second connection with a distinct nickname with explicit owner approval of full management access. Preserved the original Primary connection to first tablet.
- second tablet reads selected the expected device, with Android SDK 33, Wonderframed 0.3.6 and WebView 159.0.8154.107.
- Created Connector Check as a new managed offline app; preview checkbox/count/reset interactions passed. Preview correctly reported unavailable persistent storage.
- After owner preview approval, assigned and remotely opened the exact candidate. Existing launcher apps were preserved; the queued previous app assignment was superseded.
- Owner reported completing 3/3, with both initial checkmarks retained after returning Home and reopening, and no saving warning. These are owner-observed physical-device results, not assistant-observed touch tests.
- Final fresh second-tablet heartbeat at 2026-12-23 19:59:47 UTC reported the approved release displayed. A separate read through the original Primary connection still returned first tablet, offline since 2026-12-18 01:37:49 UTC.

## Test app and final state

- The second tablet remains assigned to Connector Check; both account connections remain installed.
- No PINs, pairings, existing app saves or household access memberships were changed.

## Limits

The runtime reported `inner_rendered: false`; fresh displayed/download evidence and the owner's task report were recorded separately. Offline reopening, process death, reboot recovery, sound, token expiry/reconnection and prolonged operation were not tested. No automated target-device attestation was submitted. This verifies the tested installation and household interaction, not every generated app or device.
