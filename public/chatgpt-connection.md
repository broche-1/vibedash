# Connect Wonderframed to ChatGPT and Dots

[Connect Wonderframed in ChatGPT](https://chatgpt.com/plugins/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6)

Ask ChatGPT to make a checklist, a family board, or a game for your household tablet. Review a private preview, approve it, then open it on the tablet. The published Wonderframed plugin works with ChatGPT; Dots can use supported plugins connected in the same ChatGPT account.

## Connect your tablet

1. Install Wonderframed on an Android 11 or newer tablet and pair it with your household account. Follow [Install with an agent](https://github.com/broche-1/vibedash#install-with-an-agent). Already paired? Keep the existing installation and saved apps.
2. Open the [published Wonderframed listing](https://chatgpt.com/plugins/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6) in the ChatGPT account you want to use. Choose **Connect**.
3. Sign into Wonderframed with the account that manages your tablet. Google sign-in now offers **Choose an account** and **Use another account**; username/password sign-in is also available.
4. Select the intended tablet and review **full tablet management access** before approving. Each connection manages one selected tablet. Connecting does not publish a screen or change its pairing.
5. Ask: “Use Wonderframed to check my tablet’s name, online status, and current display. Don’t change anything.” Confirm the tablet before asking for content.

The public flow was tested with a newly created ChatGPT Free account, including authorization, preview upload, approved assignment, and an owner-completed touch and save/reopen test. This does not establish availability of Dots on every ChatGPT plan or region, or certify every generated app. See the [verification report](https://github.com/broche-1/vibedash/blob/main/docs/connector-verification-2026-12-23.md).

## Make your first screen

Try: “Make a morning checklist for the kitchen tablet with big touch controls and saved progress. Let me preview it first.”

Open the private preview and approve the named tablet and screen before assignment. Then complete a real task on the tablet. For saved progress, check an item, return to Wonderframed Home and reopen the same app. A successful deployment alone does not establish touch or save behavior. Managed offline apps can reopen after a verified download; apps using live services have different connectivity and storage limits. Your assistant should discover current capabilities before building.

## Use another account or tablet

In ChatGPT, open **Settings → Plugins → Wonderframed → Connect another account**. Sign into the Wonderframed account that manages the other tablet, select it, and approve its full management access. Give the connection a clear nickname, such as **Kitchen tablet**. Tell ChatGPT which connection to use for each request. The existing connection can stay connected.

To switch the portal login, use **Menu → Sign out**, then **Continue with Google → Use another account**, or sign in with your other username and password. Signing out of the portal does not switch an existing ChatGPT connection. Do not unpair a tablet to change accounts.

## If Connect fails

If ChatGPT says “Couldn’t load plugin details. Reopen the plugin and try again,” open the published listing in a **new browser tab**. Alternatively, search **Wonderframed** in [Plugins](https://chatgpt.com/plugins) and choose **Connect** on the search result. Both paths reached authorization during testing after the original tab failed. The underlying ChatGPT error was not established; report continued failures rather than repeatedly approving new connections.

If the tablet is offline, open Wonderframed on it and check Wi-Fi. An old displayed report is the last known screen, not proof of what is showing now.

## Permissions and reconnection

The connection grants full management access to the selected tablet, not just read access. Access expires after 30 days and currently requires reconnecting; background token renewal is not supported. Credentials stay in ChatGPT’s managed connection flow, never in chat, app HTML, or copied setup prompts.

Disconnect an individual linked account in ChatGPT’s Wonderframed settings when you no longer need it. **Access & removal → Advanced agent credentials → Revoke all agent tokens** in the Wonderframed portal revokes all assistant access for that tablet while preserving pairing and content. Review which connections you want to keep before using that broader control.

## For developers

Customers use the public listing. A custom MCP server is only for development and compatibility testing: `https://vibedash-registry.onrender.com/mcp`, OAuth with CIMD, scope `tablet:manage`. No raw token or manual callback configuration belongs in customer setup. See [assistant authentication](https://vibedash-phi.vercel.app/assistant-auth.md) and the [agent guide](https://vibedash-phi.vercel.app/agent-guide) for current capabilities, preview approval, resource use and target-device verification.
