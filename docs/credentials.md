---
title: Credentials and authorization
description: Load, refresh, re-authorize, and revoke stored Google OAuth tokens
order: 1
module: gclientid.creds
---

`gclientid` stores OAuth client and authorized-user token JSON files under `$XDG_CONFIG_HOME/gclientid/` (normally `~/.config/gclientid/`).

## Loading and refreshing tokens

`oauth_creds` loads a stored token by account or file path, refreshes it asynchronously when expired, and optionally triggers browser re-authorization when scopes are missing or Google rejects the refresh. `refresh_creds` refreshes an existing credentials object on a worker thread and saves the updated token.

```python
creds = await oauth_creds(account='me@example.com', scopes=['https://www.googleapis.com/auth/drive'])
```

{{< doc oauth_creds >}}

{{< doc refresh_creds >}}

{{< doc reauthorize >}}

{{< doc logout >}}

{{< doc token_has_scopes >}}

## High-level provisioning and account authorization

`provision` and `authorize_account` expose the `gclientid` and `gclientid-auth` CLI workflows directly as async Python functions.

```python
await provision(desktop=True, cdp_chrome=True)
token_path = await authorize_account('me@example.com', desktop=True, cdp_chrome=True)
```

{{< doc gclientid.cli.provision >}}

{{< doc gclientid.cli.authorize_account >}}

## Helpers

{{< doc token_file >}}

{{< doc client_file >}}

{{< doc reauth_cmd >}}

{{< doc token_name >}}
