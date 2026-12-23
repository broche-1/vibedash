# Connect an assistant to Wonderframed

Wonderframed is an Android household display. An assistant connection authorizes a trusted assistant to manage one existing tablet. Connecting does not unpair the tablet or replace its content. The tablet owner must approve access.

## Secure connector requirements

Use your platform's supported connector and secure credential vault. Raw bearer credentials must not be stored in conversation memory, source files, environment variables, logs, or generated application code. Do not ask an assistant to improvise credential storage. If its platform cannot support this flow, explain the missing capability and stop connection setup.

Connection is separate from dashboard creation, publishing, and optional tile PIN configuration. During connection, make only the harmless authenticated read described below.

## ChatGPT Dots

[Install the published Wonderframed plugin](https://chatgpt.com/plugins/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6), then follow the [ChatGPT connection guide](https://vibedash-phi.vercel.app/chatgpt-connection.md). Keep credentials in the managed connection flow. The supported OpenAI CIMD client is verified from its public metadata; customers do not manually register a client. Existing registered-client flows, including Muse, remain available.

## Claude and Duet: direct custom connector

Claude/Duet can use the [Wonderframed direct custom connector](https://vibedash-phi.vercel.app/claude-connection.md), without waiting for an Anthropic directory listing. Add the registry `/mcp` URL in Claude with OAuth/CIMD, approve the intended tablet, then verify reads in Claude and Duet on the same account. Server support is implemented; real-account compatibility remains unverified. No client secret, manual client registration, legacy setup code, or raw credential in chat is needed. Grants expire after 30 days and require reconnection.

## OAuth authorization code with S256 PKCE

The registry implements OAuth authorization code for explicitly registered public clients using S256 PKCE. For providers other than the pinned ChatGPT and hosted Claude CIMD clients, client registration is an operator step, not dynamic registration. An assistant provider must supply its actual client ID and exact HTTPS callback URL to the Wonderframed operator. Do not invent a client ID or callback. Check discovery on the deployed registry before claiming a capability is enabled. A pilot Muse connection to Tab A8 completed and returned the expected device name and ID; other client configurations still need their own verification.

Use the **registry origin from the household's setup link**, not the public documentation host. Current household registry origin: `https://vibedash-registry.onrender.com`. Verify this matches the setup link; do not send a credential to an unrelated host or follow cross-host redirects with credentials.

| Setting | Value relative to the registry origin |
| --- | --- |
| Discovery | `GET /.well-known/oauth-authorization-server` |
| Authorization endpoint | `/oauth/authorize` |
| Token endpoint | `/oauth/token` |
| Grant | `authorization_code` |
| Token endpoint authentication | `none` (registered public client + PKCE) |
| Scope | `tablet:manage` |
| PKCE method | `S256`, required |
| API credential placement | `Authorization: Bearer <vault-managed access token>` |

1. Start the registered connector. Wonderframed asks the owner to sign in with Google if needed, then returns to the tablet consent screen.
2. The connector generates a PKCE verifier and random state. Open the authorization endpoint with `response_type=code`, registered `client_id`, exact `redirect_uri`, `scope=tablet:manage`, `state`, `code_challenge`, and `code_challenge_method=S256`.
3. Wonderframed shows the assistant's registered name, lets the owner choose one tablet they already manage, and explains the full permission. The owner explicitly allows or cancels. The connector must verify returned state and issuer (`iss`).
4. The connector exchanges the short-lived code using a form-encoded POST with `grant_type=authorization_code`, `client_id`, identical `redirect_uri`, `code`, and `code_verifier`. Codes expire after two minutes and can be exchanged once.
5. The token response contains `access_token`, `token_type=Bearer`, `expires_in=2592000`, and `scope=tablet:manage`. The connector stores the token in its secure vault. No refresh-token grant is provided; reconnect after 30 days. Never expose the token to chat.
6. Verify access using `GET /v1/agent/device`. Report the returned tablet name. If the device response includes `onboarding.needs_first_screen`, immediately offer two relevant starter dashboard ideas and ask which to try. Follow `onboarding.next_action`; read the agent guide, show a preview and obtain approval before assigning any content. Otherwise ask what the household would like to change.

`tablet:manage` grants the existing full tablet agent permission: read status and private content, publish/assign content, configure tiles and protection, and manage household access. It is not read-only. Treat this as full access to the selected tablet. There is no access to other tablets through this token.

The owner can revoke access under **Access & removal → Advanced agent credentials → Revoke all agent tokens**. This revokes all assistant tokens for that tablet; it preserves pairing and content. Removing the approving household member also revokes their tokens. An expired/revoked token returns 401; reconnect rather than retrying writes.

## API-key connector fallback

If the assistant platform supports a hosted secure API-key collection page but cannot use this OAuth client type, the owner can create a token under **Access & removal → Advanced agent credentials → Create agent token** and enter it directly into the platform's hosted vault page. Use the documented registry host and bearer-header placement. The assistant must never request the token in chat. These existing manually issued tokens remain valid until revoked. This is a manual fallback, not the normal OAuth experience.

## Legacy runtime setup links

`/v1/connect/{id}` is a legacy code-approval flow for runtimes that explicitly support secure generation and storage of a credential. It is not a substitute for a platform connector or vault. A six-digit approval code is not a tile-protection PIN. If secure generated-credential storage is unavailable, do not start this flow. Existing approved connections continue to work.

## Operator registration

Set `WONDERFRAMED_OAUTH_CLIENTS` on the registry service to a JSON object, for example:

```json
{"registered-client-id":{"name":"Assistant name","redirect_uris":["https://provider.example/oauth/callback"]}}
```

The example is a placeholder, not a working Muse registration. Obtain the actual values from the provider's connector configuration. Redirects are exact matches, with no wildcard registration. Only HTTPS callbacks are accepted. No client secret is used; S256 PKCE is mandatory. Clients requiring confidential-client authentication, refresh tokens, or dynamic registration are not supported by this version. The pinned OpenAI CIMD identity is handled separately from this operator registration map.

Security design follows [OAuth 2.0 Security Best Current Practice (RFC 9700)](https://www.rfc-editor.org/rfc/rfc9700.html). Existing Google sign-in identifies the owner; it is separate from the assistant's OAuth grant.
