# Connect Wonderframed to Claude and Duet

This direct custom connector does not require an Anthropic directory listing or review. Wonderframed implements the hosted Claude OAuth client; a real Claude/Duet account test is still pending. Duet shares connections with the same Claude account, according to Anthropic. No APK update or tablet re-pairing is needed.

## Start from the tablet

Scan the QR code on the tablet with your phone. Sign in to Wonderframed, pair and name the tablet, then choose **Claude / Duet**. Copy the setup message and send it to your usual Claude or Duet conversation. The message includes your tablet name and the correct registry MCP URL, without credentials.

Your agent should read this guide, handle the steps its available tools support, and guide you only through actions it cannot perform. It must not claim that a connector is installed or working without an actual tool result. You initiate the connection and complete sign-in and consent yourself; do not share credentials in chat. If your agent cannot add a custom connector, use the manual steps below.

## Instructions for the connecting agent

- If Wonderframed tools are already available, check the connection before asking the owner to install anything again.
- Use the exact registry MCP URL in the owner's setup message. Otherwise use the default below. Never use the public documentation website as the MCP server.
- Help with connector setup only through your available supported tools. Do not assume that you can configure your own connectors. If you cannot, give the owner the next necessary manual step and wait for them to finish.
- Leave sign-in and explicit approval of full tablet access to the owner. Never generate, request, or retain raw credentials in chat, memory, files, or code. Do not use the legacy setup-code flow.
- After authorization, call `get_tablet` and `get_capabilities`. Report the actual tablet name, ID, online status, and current display. If the name differs from the owner's setup message, stop and ask them to confirm the intended tablet.
- Connection setup does not authorize publishing, settings changes, or replacement of the current screen. Once actual tool calls verify the connection, ask what the owner would like on the tablet. When they request content, follow the agent guide, show a preview, and obtain approval before assignment.
- If the tools are missing in Duet, have the owner check the connector in Claude using the same account. Treat Claude and Duet tool-call verification separately; success in one does not prove the other.

## Manual connector setup

1. In the Claude account you will use for Duet, open **Customize → Connectors → Add → Add custom connector**. On a managed Team account, an organization owner may need to add the connector first.
2. Name it **Wonderframed**. Enter `https://vibedash-registry.onrender.com/mcp` as the remote MCP server URL. Use your household registry's `/mcp` URL if it differs; the documentation website is not the MCP server.
3. Use **OAuth**, with **Claude's OAuth client (CIMD)** if the form asks. Leave client ID, client secret, and API key fields empty. Do not choose DCR. No operator registration or credential in chat is needed.
4. Choose **Connect**. Sign into Wonderframed with the account that owns the tablet, select the intended tablet, and explicitly approve full tablet management access. Existing pairing, content, and other assistants remain in place.
5. Ask Claude: “Use Wonderframed to check the connected tablet's name, ID, online status, and current display. Don't change anything.” Confirm the result names the correct tablet.
6. Open Duet using the same Claude account and ask the same question. Duet requires an eligible paid Claude plan. Verify an actual tool result in both surfaces before claiming compatibility.

The grant lasts 30 days. This version does not issue refresh tokens; reconnect when it expires. Revoking all agent tokens under the tablet's **Access & removal** also revokes this connection and other assistant tokens, while preserving tablet pairing and saved content.

## First app and current limits

After the connection check, ask the assistant to discover capabilities, upload a small managed app candidate, and show its private preview. Approve the preview and named tablet before assignment. Reuse the same `app_id` for updates to preserve tablet saves. Follow the [agent guide](https://vibedash-phi.vercel.app/agent-guide), and verify the actual task on the physical tablet; deployment status `active` only confirms page loading.

MCP tools cover tablet status, runtime capabilities, launcher configuration, app library/source, deployment history, managed candidate upload and assignment, static dashboards, and supported hosted-app assignment. The OAuth grant is full tablet management, even though the current MCP tools do not expose household invitations, unpairing, deletion, or PIN changes. Tool approval fields help guide the assistant but do not prove a human approved an action.

Custom connectors do not currently provide Claude's beta binary file transfers. Do not promise photo/video upload through this connector. Small HTML apps use the existing text tool arguments. Long-running Duet routines may need reconnecting after token expiry.

## Troubleshooting

- **Authentication fails:** confirm the exact registry `/mcp` URL and OAuth/CIMD selection. Do not invent a client ID or switch to a raw agent token. Existing Muse/portal agent tokens are not accepted by MCP.
- **Sign-in works but no tablet result appears:** authorization approval alone is not a completed tool test. Check the tablet portal's connection notice, then retry a read in Claude. Record the error without credentials.
- **Claude works but Duet does not:** confirm both use the same account and the connector is enabled. Report this as a Duet-specific failure; don't re-pair the tablet.
- **New deployment or metadata is not visible:** Claude caches discovery metadata for about five minutes. Retry after that window; check the server deployment before changing settings.
- **The form offers different authentication options:** record their labels and stop before entering secrets. This integration supports the hosted public Claude client, not Claude Code's localhost callbacks or enterprise automatic sign-in.

## Operator details

Claude client ID: `https://claude.ai/oauth/mcp-oauth-client-metadata`.
Exact callback: `https://claude.ai/api/mcp/auth_callback`.

Wonderframed fetches only pinned client metadata URLs over HTTPS without redirects, limits responses to 16 KiB, and caches verified metadata for five minutes. Claude's document uses `token_endpoint_auth_method: "none"`; both this singular form and OpenAI's supported-methods list are understood. Callback matching, S256 PKCE, owner consent, one-use authorization codes, revocation, and exact `/mcp` resource binding remain required. An unavailable or changed metadata document fails closed; there is no arbitrary client URL fetch or open DCR endpoint.

Validate with `python3 -m unittest control_plane.test_mcp control_plane.test_assistant_oauth control_plane.test_claude_connection -q`. Automated tests do not establish live Claude/Duet compatibility. The connection needs only a server deployment; no Claude credentials are held by Wonderframed.

Sources checked December 11, 2026: [Duet account connections](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet), [custom connector setup](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp), [Claude authentication](https://claude.com/docs/connectors/building/authentication), and [Claude public client metadata](https://claude.ai/oauth/mcp-oauth-client-metadata).
