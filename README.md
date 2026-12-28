# gclientid

Use Google APIs from Python with a refreshable token for each Google account. `gclientid` handles project setup and authorization in a signed-in Chrome. No `gcloud` installation or existing credentials are required.

## Install

```bash
pip install gclientid
```

## Quick start

For Gmail, start with a signed-in Chrome that [allows remote debugging](#1-choose-a-browser-for-oauth-setup):

```bash
gclientid --authorize me@example.com --preset gmail
```

That sets up the client and authorizes Gmail for this account. For another account on the same client:

```bash
gclientid-auth other@example.com --preset gmail
```

## Setup options

### 1. Choose a browser for OAuth setup

Provisioning needs access to a Google Cloud Console session. Choose either approach.

**Your normal Chrome:** enable **Allow remote debugging** in `chrome://inspect/#remote-debugging`, then run `gclientid` normally. Chrome asks you to approve the connection. This is convenient when your usual browser is already signed into the Cloud account that should own the project.

**Dedicated CDP Chrome:** install the launcher once:

```bash
fastcdp-setup
```

Open **CDP Chrome** from the launcher that command creates. On macOS it is in `~/Applications/CDP Chrome.app`. In that browser, open `https://console.cloud.google.com/` and sign into the account that should own the project. Complete any passkey or other verification prompt. CDP Chrome has a separate profile; being signed into normal Chrome does not sign you into CDP Chrome.

Leave CDP Chrome running, then use:

```bash
gclientid --cdp-chrome
```

CDP Chrome does not show a connection-approval prompt. `fastcdp-setup` creates its launcher; it does not open the browser or sign you in.

### 2. Create the project and OAuth client

```bash
gclientid
```

This finds or creates your default project through the signed-in Cloud Console, configures branding, scopes, and consent, publishes an External app as an unverified production application, and creates a Web OAuth client. It then authorizes the project owner for Google Cloud access and batch-enables the APIs of the `max` preset. An existing usable Cloud token is reused without another authorization. No existing token is needed for a first run.

The default project ID is `gclientids-` plus a hash of the signed-in account's email, so it is the same on every machine and every run. Reruns reuse the existing project and saved client. They query enabled services and enable only missing APIs. Branding and scopes are read from the Console and saved only when changes are needed.

The Web client is registered with `http://127.0.0.1:53682/` for the local callback, `https://oauth.appapis.org/redirect` for remote authorization, and `http://localhost:<port>/redirect` and `http://127.0.0.1:<port>/redirect` for ports 5001, 5002, 8000, and 8080. A local [fasthtml](https://www.fastht.ml/) app can sign in with the same client. Add more with one `--redirects` per URI; re-running registers any the client lacks.

A Desktop client for software you distribute, which accepts any loopback port and has no redirect list, is one flag away and lives in the same project:

```bash
gclientid --desktop
```

Google's API Services terms checkbox is accepted automatically. To pause for manual acceptance instead:

```bash
gclientid --no-accept-terms
```

Provisioning writes `config.ini`, `oauth-client.json` (or `oauth-client-desktop.json`), and the owner's Cloud token when a new authorization is needed. That setup grant requests only identity and Cloud access, **not Gmail or Drive data**. When Google shows a verification or passkey screen, gclientid prints a message, brings the tab forward, and waits up to ten minutes for you to complete it. Automation resumes after verification.

When an existing gclientid token has `cloud-platform` access, `--owner` instead creates and configures the project through Resource Manager and Service Usage:

```bash
gclientid --owner me@example.com
```

`gclientid` checks that the signed-in Console account matches `--owner` before it creates a project, grants roles or enables APIs. API provisioning grants the owner explicit Service Usage Consumer access. `--internal` requires this path because the owner token resolves the Workspace organization.

The default External setup prepares an owner token automatically. To add Cloud access to an account with an existing client:

```bash
gclientid-auth me@example.com --preset cloud
```

### 3. Authorize a Google account when needed

```bash
gclientid-auth me@example.com
```

`gclientid-auth` uses the saved browser, or normal Chrome when none is configured. It handles consent and receives the result on a one-shot listener at `127.0.0.1:53682`. Confirm the debugging connection in normal Chrome and complete any passkey prompts. This command never changes the saved settings.

When a Workspace login makes Chrome offer to create a managed browser profile, gclientid selects **Use Chrome without an account** and returns to the authorization tab. This keeps the dedicated CDP profile usable with multiple Google accounts. Native passkey and Touch ID prompts still require the user.

Use the dedicated CDP Chrome profile instead with:

```bash
gclientid-auth me@example.com --cdp-chrome
```

The authorized data account can differ from the Cloud Console account that owns the project. The email supplies a Google login hint, selects the token file, and verifies the returned identity before the token is saved.

Authorize the Desktop client instead of the Web client with `--desktop`. Its listener uses whichever loopback port is free, and its token is stored separately:

```bash
gclientid-auth me@example.com --desktop
```

For SSH sessions or containers where the CLI and browser are on different machines:

```bash
gclientid-auth me@example.com --remote
```

The URL is printed and opened in the default browser. Click **Copy** on the appapis result page and paste its compact `code=...&state=...` result into the waiting CLI. Add `--no-open-browser` when the browser is on another machine. The PKCE verifier remains on the machine running gclientid. Only the Web client can use this route.

For `gclientid --authorize EMAIL`, the same Chrome connection handles setup and local authorization. With `--remote`, setup still needs Chrome. Both the owner's Cloud grant (when needed) and the data grant use appapis copy/paste.

## Access presets

Provisioning declares every scope in the `max` preset on the project and enables every API it needs. Any later authorization can therefore request any subset without touching the Console again. Presets choose what one authorization requests:

- `google-apps`, the default, requests broad access to Gmail, Drive, Calendar, Contacts, Tasks, Docs, Sheets, and Slides.
- `gmail` requests identity information and unrestricted Gmail access.
- `cloud` requests only identity and Google Cloud access; provisioning uses it for the owner setup grant.
- `colab` requests identity and Google Colab access and enables the Colab API.
- `workspace-addon` requests identity and Google Cloud access and enables the APIs needed to manage Workspace add-on deployments.
- `developer` combines `google-apps` with `cloud-platform`. Cloud access remains limited by the authorized account's IAM roles.
- `workspace-admin` combines `google-apps` with broad Admin SDK and Enterprise License Manager access. Admin operations remain limited by the account's Workspace privileges.
- `max` covers all the built-in scopes and APIs, including Workspace Add-ons.
- `identity` requests identity alone. Token recovery uses this base to request the scopes on a particular grant.

`gclientid --preset` sets the default only when run without `--authorize`. Both `gclientid --authorize EMAIL --preset` and `gclientid-auth EMAIL --preset` choose a preset for one grant:

```bash
gclientid --preset max
gclientid-auth me@example.com --preset gmail
```

`gclientid --apis` enables additional services. `gclientid --scopes` declares extra scopes on the project and saves them for all later grants, even when combined with `--authorize`:

```bash
gclientid --scopes https://www.googleapis.com/auth/forms.body,https://www.googleapis.com/auth/forms.responses.readonly --apis forms.googleapis.com
```

Use one comma-separated list per option. For extra scopes on just one authorization, use `gclientid-auth`:

```bash
gclientid-auth me@example.com --preset colab --scopes https://www.googleapis.com/auth/drive
```

### Internal Workspace applications

Use `--internal` when every user belongs to the Cloud project's Google Workspace or Cloud Identity organization:

```bash
gclientid --owner me@example.com --internal --preset workspace-addon
gclientid-auth me@example.com --internal
```

The owner email's domain is resolved to its Cloud organization through Resource Manager, and the project is created under it. Internal credentials are kept alongside, rather than replacing, the default External profile: `config-internal.ini`, `oauth-client-internal.json`, and `oauth-token-<account>-internal.json`.

## Stored files

Credentials and settings live directly under `$XDG_CONFIG_HOME/gclientid/`, normally `~/.config/gclientid/`:

```text
config.ini
oauth-client.json
oauth-client-desktop.json
oauth-token-alice@example.com.json
oauth-token-alice@example.com-desktop.json
oauth-token-bob@example.com.json
config-internal.ini
oauth-client-internal.json
oauth-token-alice@example.com-internal.json
```

`config.ini` records the project, application name, default preset, custom scopes/APIs, the browser you use, and whether tokens re-authorize automatically. `oauth-client.json` holds Google's Web client and `oauth-client-desktop.json` the Desktop client, in the `web` and `installed` shapes Google's own downloads use. Each verified account gets one `oauth-token-<account>.json` per client in google-auth's authorized-user format. Credential JSON files are written with private permissions (`0600`, or `0640` when both `$HOME` and the parent directory have setgid with matching GIDs).

gclientid also loads, refreshes, and revokes these tokens, and [fastgws](https://answerdotai.github.io/fastgws/) re-exports the same functions from `fastgws.auth`. A refresh failure names the `gclientid-auth` command that recreates the grant:

```python
from gclientid import oauth_creds

creds = await oauth_creds(account='alice@example.com')
desktop = await oauth_creds(account='alice@example.com', desktop=True)
```

Pass `--output` to either command to use another credential directory. The `--owner` grant still comes from the default directory's External Web client. Provisioning converges on the requested state and never replaces an existing client; successful authorization replaces only the selected account's token.

## How authorization is protected

Every authorization request uses a fresh random `state` and PKCE verifier. The verifier stays in the waiting gclientid process. `oauth.appapis.org` only displays the short-lived callback parameters needed by the CLI: `code` and `state`, or Google's error fields. gclientid validates `state` before exchanging the single-use code.

Google access tokens normally last about one hour. The saved refresh token obtains replacements automatically. Production refresh tokens have no fixed lifetime, but Google can invalidate one after six months without use, explicit revocation, account security changes, or other security events.

Before opening OAuth, gclientid checks that a saved refresh token matches the client, account, and requested scopes, then verifies it with Google's token endpoint. If it is missing or unusable, the first authorization request includes explicit consent. Otherwise Google may omit a new refresh token and gclientid retains the verified one. Authorization always uses one browser/copy-paste round trip; it never launches a second consent flow.

## Automatic re-authorization

A stored token stops working when Google rejects a refresh: a Workspace session policy asked for fresh proof of identity, the refresh token was revoked or idle for six months, or an account security change invalidated it. Every case has one repair, a new browser authorization, and gclientid can run it for you.

Setup saves `reauth = true` by default and remembers the browser (`chrome` or `cdp-chrome`). Rerunning setup preserves `reauth = false`. To switch back from CDP Chrome, set `browser = chrome` in the same file.

If a token is missing, lacks required scopes or fails to refresh, `oauth_creds` tries once in the saved browser. It requests identity, the previous grant's scopes and any newly required scopes. With no recorded or required scopes, it uses the saved preset. Configured extra scopes still apply.

Set `reauth = false` to get the equivalent `gclientid-auth` command instead. The command includes any required scopes, client flags, browser choice and custom token directory. A copied token without a config defaults to manual recovery. If the filename doesn't identify a gclientid account, replace the token directly. Pass `reauth=True` or `reauth=False` to override the setting for one call.

Nothing here uses Google's RAPT protocol. A full authorization satisfies the same policy and also replaces the refresh token, so gclientid keeps one identity path.

## Personal, unverified applications

The intended setup is one Cloud project and OAuth client per developer or small team. gclientid configures an **External**, **In production**, unverified application. Google warns that sensitive or restricted scopes require verification, but an unverified personal-use application can still authorize up to 100 distinct users over its lifetime. Verification is needed to remove the warning or exceed that cap.

Do not leave a Gmail application in **Testing**: test users need an allowlist, and grants involving Gmail expire after seven days. An unverified production application avoids both limitations.

Google may still require a passkey or Touch ID for a broad grant even when the account is already signed in. Those are browser-native security decisions; complete them in the browser. An immediate repeat often reuses Google's recent authentication and does not prompt again.

## Python API

`provision` returns the saved client path. `authorize_account` uses an existing client and returns the token path. The Python keywords `Project`, `Name` and `Output` give the CLI its `-p`, `-n` and `-o` flags. Pass lists for `scopes`, `apis` and `redirects`.

```python
from gclientid import authorize_account, provision

client_path = await provision(authorize='me@example.com', desktop=True, cdp_chrome=True)
token_path = await authorize_account('other@example.com', desktop=True, cdp_chrome=True)
```

Use `console_account(page)` to identify the signed-in owner. Pass the page and project ID to `ConsoleProject` once. Call its `ensure_project_ui` method to find or create the project without Cloud credentials. For finer control, call `setup_auth`, `set_branding`, `set_scopes`, and `publish_app` separately instead of `configure_app`. `set_branding` returns whether it changed anything. `set_scopes` adds missing scopes and returns the added list. `publish_app` is for External apps. See `doc(gclientid.skill)` for the semi-interactive workflow and credential-file handoff.

`enable_apis` uses Service Usage with Cloud credentials. `provision_project` handles both the project and API steps through REST. To set up an Internal client, sign in to the Console as the owner. `ensure_client` registers extra redirects when creating the client or adds missing ones on a rerun. It returns the file path, not the secret:

```python
from gclientid import ConsoleProject, client_file, console_account, connect_browser, provision_project

project_id = 'gclientids-your-unique-suffix'
cdp, page = await connect_browser()
owner = await console_account(page)
await provision_project(owner, project_id, name='gclientids', domain='example.com',
    apis=['cloudresourcemanager.googleapis.com', 'gsuiteaddons.googleapis.com'])

project = ConsoleProject(page, project_id)
await project.configure_app(internal=True, support_email=owner)
client_path = await project.ensure_client(client_file(internal=True), redirects=['http://localhost:3000/redirect'])
```

`connect_browser()` targets normal Chrome and gives the user up to 60 seconds to approve the debugging connection. Use the dedicated profile with `connect_browser(default_browser=False)`.

Authorization can reuse an existing CDP connection; without one it opens the system's default browser and still receives the local callback automatically:

```python
from gclientid import authorize_google

token = await authorize_google(
    'oauth-client.json',
    'oauth-token.json',
    preset='google-apps',
    account='me@example.com')
```

Pass `cdp=cdp` to open the flow in a particular CDP browser, or `remote=True` to print the appapis URL and read its copied result. Both paths verify the account and write the same standard authorized-user token.

Project deletion is also available. Google treats this as a recoverable shutdown for 30 days:

```python
from gclientid import delete_project

await delete_project('me@example.com', project_id)
```

See [DEV.md](DEV.md) for the API and remaining Cloud Console implementation details, and the [privacy policy](https://answerdotai.github.io/gclientid/privacy/).

## Development

```bash
pip install -e .[dev]
```

Publish the version specified by `project.version` in `pyproject.toml` with:

```bash
ship-release
```
