# Connect Wonderframed to ChatGPT Dots

A Wonderframed MCP connection lets ChatGPT use tools for one tablet selected by its owner. Dots can use supported plugins installed and connected in the same ChatGPT account. You do not need to ask your Dot to create a credential or discover a callback URL.

## Customer availability

Wonderframed is not yet published in the general ChatGPT plugin directory. The private pilot connection is not a customer install link. Once the public plugin is approved and published, choose ChatGPT Dots during Wonderframed setup and follow the install link. Install/connect it in the ChatGPT account that owns your Dot, sign into Wonderframed with the tablet owner's Google account, choose the tablet, and approve access. No custom-server configuration, client ID, callback, or raw token is part of that customer flow.

Until publication, Wonderframed must not direct new households through the developer setup below as if it were finished onboarding.

## Developer-only pilot connection

After the MCP implementation is deployed, create a private test plugin in ChatGPT's Plugins screen using **Add custom MCP server**:

- Name: **Wonderframed**
- MCP server URL: `https://vibedash-registry.onrender.com/mcp`
- Authentication: **OAuth**
- Client registration: **Client ID Metadata Document (CIMD)** when the form exposes that choice; discovery advertises this mode.
- Scope: `tablet:manage`

No client secret, user-specific client ID, API key, or manual registration is needed for the supported ChatGPT CIMD flow. Do not select the legacy setup-link/code flow. If the form does not offer or discover CIMD, stop and report the exact options rather than guessing client settings. A callback-specific OpenAI client identity is not supported by this version.

Install/connect the private plugin, sign into Wonderframed with the tablet owner's Google account, choose the intended tablet, and explicitly approve access. Then ask ChatGPT or your Dot: “Use Wonderframed to check the connected tablet's name, ID, online status, and current display. Don't change anything.” Confirm the returned tablet is correct before publishing.

The connection grants full management access to the selected tablet, not just read access. It expires after 30 days, with no refresh-token grant in this version. Reconnect when it expires. Revoking all agent tokens in the owner portal also revokes this connection, while preserving pairing and saved content. A separate Muse connection remains valid unless you revoke all tablet tokens.

## Updating a private connection

After adding server tools, open ChatGPT → Plugins → Manage → Wonderframed → **Refresh tools**. Confirm the assistant can see `rename_tablet` and `switch_tile` before promising either action. See the agent guide for shared names and display verification.

## Tools in the first version

Read tablet status, runtime capabilities, launcher configuration, app library, app source, and deployment history. Upload a managed HTML app candidate for private preview without changing the screen. After owner approval, assign a managed app, publish a static dashboard, or assign a standalone hosted app. App assignment still requires the reviewed current deployment ID; stale assignments are rejected. Raw tokens never enter tool arguments or results.

Tool descriptions and schema approval fields help the assistant follow the workflow; they are not proof that a human approved a particular action. Review ChatGPT plugin action permissions. The OAuth scope is full tablet management even though this first MCP tool set does not expose household invitations, unpairing, deletion, or PIN updates. Use existing authorized agent/portal interfaces for those operations.

Keep each app's `app_id` stable across updates so tablet saves remain associated with it. Follow the [agent guide](https://vibedash-phi.vercel.app/agent-guide) for compatibility, resource use, preview approval, and actual tablet task verification. An active deployment alone does not prove that a game or dashboard works correctly.

## Operator details

The MCP endpoint implements stateless Streamable HTTP with JSON responses and no SSE channel or session IDs. Protected-resource metadata is at `/.well-known/oauth-protected-resource/mcp`. Discovery points to the existing registry authorization server.

OpenAI's client identity is `https://chatgpt.com/oauth/client.json` with exact callback `https://chatgpt.com/connector_platform_oauth_redirect`. The registry verifies this pinned, public metadata document over HTTPS without redirects, limits the response to 16 KiB, and caches it for five minutes. Other arbitrary metadata URLs are rejected; there is no open dynamic registration or user-controlled outbound fetch. S256 PKCE, issuer identification, owner approval, and exact callback checks remain required. MCP tokens are bound to the exact registry `/mcp` resource; existing Muse and legacy tokens cannot be used at the MCP endpoint.

`plugins/wonderframed` contains a portable plugin package for testing and future submission. It has no secrets or lifecycle hooks. Creating a private connection is not a public directory publication. Public distribution and a real ChatGPT/Dots authorization/tool-call test must be verified separately; unit tests alone do not establish live compatibility.

References: [OpenAI authentication](https://developers.openai.com/plugins/build/auth), [plugin packaging](https://developers.openai.com/plugins/build/plugins), [Dots plugin permissions](https://help.openai.com/en/articles/20001529-dots-privacy-security-and-safety-faqs).
