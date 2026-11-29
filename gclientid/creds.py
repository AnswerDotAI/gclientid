"""Load, refresh, re-authorize, and revoke stored Google OAuth tokens.

`gclientid` stores OAuth client and authorized-user token JSON files under `$XDG_CONFIG_HOME/gclientid/` (normally `~/.config/gclientid/`). Call `oauth_creds` to load and transparently refresh a stored token without blocking the asyncio event loop, `refresh_creds` to refresh an existing `Credentials` object, `reauthorize` to re-run browser consent when scopes are missing or a refresh fails, and `logout` to revoke and delete a token.

```python
creds = await oauth_creds(account='me@example.com', scopes=['https://www.googleapis.com/auth/drive'])
```

Token functions raise `ValueError` for ambiguous or missing selectors, missing or invalid tokens when `reauth` is disabled, unrecoverable refresh failures, or non-`gclientid` filenames passed to `reauthorize`, and `google.auth.exceptions.TransportError` or `httpx2.HTTPError` on network failures.
"""
# - order: 1
# - title: Credentials and authorization

import asyncio, json, shlex
from pathlib import Path
from urllib.parse import quote, unquote

import httpx2
from fastcore.basics import ifnone
from google.auth import transport
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from pyskills.core import allow

from .config import oauth_settings, output_dir

__all__ = ['oauth_creds', 'refresh_creds', 'reauthorize', 'logout', 'token_has_scopes', 'token_file', 'client_file', 'token_name', 'reauth_cmd']


class _HttpxResponse(transport.Response):
    def __init__(self, r): self._r = r
    @property
    def status(self): return self._r.status_code
    @property
    def headers(self): return self._r.headers
    @property
    def data(self): return self._r.content


class _HttpxRequest(transport.Request):
    def __init__(self, client=None): self._client = client
    def __call__(self, url, method='GET', body=None, headers=None, timeout=120, **kwargs):
        req = self._client.request if self._client is not None else httpx2.request
        try: return _HttpxResponse(req(method, url, content=body, headers=headers, timeout=timeout, **kwargs))
        except httpx2.HTTPError as e: raise TransportError(e) from e


def _suffix(internal=False, desktop=False): return ('-internal' if internal else '') + ('-desktop' if desktop else '')


def _reauth_default(token_path):
    "Whether the store holding `token_path` asks for automatic re-authorization (`reauth = true` in its config)"
    account,internal,_ = token_name(token_path)
    return bool(account) and oauth_settings(Path(token_path).parent, internal=internal).get('reauth') == 'true'


def _save_creds(creds, token_path):
    "Write `creds` back over the token file, keeping the verified `account`"
    token_path = Path(token_path).expanduser()
    token_path.parent.mkdir(parents=True, exist_ok=True)
    existing = json.loads(token_path.read_text()) if token_path.exists() else {}
    data = {**existing, **json.loads(creds.to_json())}
    if existing.get('account'): data['account'] = existing['account']
    token_path.write_text(json.dumps(data))
    token_path.chmod(0o600)
    creds.token_path = token_path
    return creds


def _refresh_error(creds, err):
    "Explain a Google refresh failure and how to recover"
    cmd = reauth_cmd(getattr(creds, 'token_path', ''))
    if 'Reauthentication is needed' in str(err):
        account = f' for {creds.account}' if creds.account else ''
        return ValueError(f'Google Cloud session expired{account}; run `{cmd}` to reauthenticate')
    return ValueError(f'Token refresh failed; run `{cmd}` to reauthorize')


"""## Loading, refreshing, and revoking tokens"""


@allow
async def oauth_creds(
    token_path:Path|str|None=None, # Explicit authorized-user token JSON path (mutually exclusive with `account`)
    scopes:list[str]|tuple[str, ...]|None=None, # Required OAuth scopes; `None` accepts whatever scopes the token already holds
    account:str|None=None, # Google account email whose stored token to load (mutually exclusive with `token_path`)
    internal:bool=False, # Select the Internal-audience token when loading by `account`?
    desktop:bool=False, # Select the Desktop-client token when loading by `account`?
    reauth:bool|None=None, # Run `gclientid-auth` on missing/insufficient/expired tokens (`None` follows store `reauth` config)
) -> Credentials: # Valid `google.oauth2.credentials.Credentials` with `.token_path` attached
    """Load OAuth credentials from `token_path` or from the stored token for `account`.

    Refreshes expired tokens asynchronously via `refresh_creds` and writes updated tokens back to disk. When `reauth` is enabled (or `None` with `reauth = true` in the store config), missing tokens, missing `scopes`, or rejected refreshes trigger one browser `reauthorize` pass.

    `@allow` is applied at definition so every imported copy is the sandbox-tracked wrapper: an expired token is refreshed on a worker thread, where only a tracked call's context survives the audit.
    """
    if account and token_path: raise ValueError('Pass either `account` or `token_path`, not both')
    if not account and not token_path: raise ValueError('Pass `account` or `token_path`')
    path = Path(token_path).expanduser() if token_path else token_file(account, internal, desktop)
    reauth = _reauth_default(path) if reauth is None else reauth

    creds = Credentials.from_authorized_user_file(str(path)) if token_has_scopes(path, scopes) else None
    if creds: creds.token_path = path
    if creds and creds.valid: return creds
    if creds and creds.expired and creds.refresh_token: return await refresh_creds(creds, reauth=reauth)
    missing = sorted(set(scopes) - set(json.loads(path.read_text()).get('scopes', []))) if scopes and path.exists() else []
    if reauth: return await reauthorize(path, scopes=missing)
    detail = f' lacks scopes {", ".join(missing)}' if missing else ' is missing or invalid'
    raise ValueError(f'Token {path}{detail}; run `{reauth_cmd(path)}` to authorize it')


async def refresh_creds(
    creds:Credentials, # Existing `google.oauth2.credentials.Credentials` instance to refresh
    token_path:Path|str|None=None, # Destination token JSON file; defaults to `creds.token_path`
    reauth:bool|None=None, # Run `reauthorize` when Google rejects the refresh (`None` follows store config)
) -> Credentials: # Refreshed `Credentials` saved to `token_path` when set
    """Refresh `creds` on a worker thread and persist the updated token to `token_path`.

    When Google rejects the refresh with `RefreshError` and `reauth` is enabled, runs one `reauthorize` call instead of raising `ValueError`.
    """
    token_path = ifnone(token_path, getattr(creds, 'token_path', None))
    try: await asyncio.to_thread(creds.refresh, _HttpxRequest())
    except RefreshError as e:
        if token_path and (_reauth_default(token_path) if reauth is None else reauth): return await reauthorize(token_path)
        raise _refresh_error(creds, e) from e
    if token_path: _save_creds(creds, token_path)
    return creds


async def reauthorize(
    token_path:Path|str, # Stored `gclientid` token JSON path encoding account and client flags
    scopes:list[str]|tuple[str, ...]|None=None, # Extra OAuth scopes to request alongside the stored preset
) -> Credentials: # Fresh `Credentials` loaded from `token_path` with `.token_path` set
    "Run the stored token's `gclientid-auth` workflow in the configured browser, adding `scopes`, and return fresh credentials."
    from .cli import authorize_account
    path = Path(token_path)
    account,internal,desktop = token_name(path)
    if not account: raise ValueError(f'Cannot re-authorize {path}: not a gclientid token file')
    cfg = oauth_settings(path.parent, internal=internal)
    await authorize_account(account, path.parent, scopes=scopes, internal=internal, desktop=desktop, cdp_chrome=cfg.get('browser') == 'cdp-chrome')
    creds = Credentials.from_authorized_user_file(str(path))
    creds.token_path = path
    return creds


async def logout(
    token_path:Path|str|None=None, # Explicit token JSON path (mutually exclusive with `account`)
    account:str|None=None, # Google account email whose stored token to revoke (mutually exclusive with `token_path`)
    internal:bool=False, # Select the Internal-audience token when revoking by `account`?
    desktop:bool=False, # Select the Desktop-client token when revoking by `account`?
) -> None:
    "Revoke the token with Google and delete its local file; no-op if the file does not exist."
    if account and token_path: raise ValueError('Pass either `account` or `token_path`, not both')
    if not account and not token_path: raise ValueError('Pass `account` or `token_path`')
    path = Path(token_path).expanduser() if token_path else token_file(account, internal, desktop)
    if not path.exists(): return
    tok = json.loads(path.read_text())
    tok = tok.get('refresh_token') or tok.get('token')
    if tok:
        async with httpx2.AsyncClient(timeout=10) as c:
            r = await c.post('https://oauth2.googleapis.com/revoke', data={'token': tok})
            if r.status_code != 400: r.raise_for_status()
    path.unlink()


def token_has_scopes(
    token_path:Path|str, # Authorized-user token JSON path to check
    scopes:list[str]|tuple[str, ...]|None, # Required OAuth scopes (`None` matches any existing token)
) -> bool: # `True` when `token_path` exists and includes every scope in `scopes`
    "Return whether the authorized-user token file at `token_path` includes all of `scopes`."
    token_path = Path(token_path).expanduser()
    if not token_path.exists(): return False
    if scopes is None: return True
    saved = set(json.loads(token_path.read_text()).get('scopes', []))
    return set(scopes).issubset(saved)


"""## Helpers"""


def token_file(
    account:str, # Authorized Google account email
    internal:bool=False, # Token for the Internal-audience client?
    desktop:bool=False, # Token for the Desktop client?
    output:Path|str|None=None, # Credential directory; `$XDG_CONFIG_HOME/gclientid` if omitted
) -> Path: # Path to `oauth-token-<account>[-internal][-desktop].json`
    "Return the path of the stored authorized-user token JSON for `account`."
    return output_dir(output)/f'oauth-token-{quote(account.casefold(), safe="@._+-")}{_suffix(internal, desktop)}.json'


def client_file(
    internal:bool=False, # The Internal-audience client?
    desktop:bool=False, # The Desktop client instead of the Web client?
    output:Path|str|None=None, # Credential directory; `$XDG_CONFIG_HOME/gclientid` if omitted
) -> Path: # Path to `oauth-client[-internal][-desktop].json`
    "Return the path of the stored OAuth client JSON."
    return output_dir(output)/f'oauth-client{_suffix(internal, desktop)}.json'


def token_name(
    token_path:Path|str, # Stored token filename or path
) -> tuple[str, bool, bool]: # `(account, internal, desktop)`; `account` is `''` if the filename does not match `oauth-token-*`
    """Decode `(account, internal, desktop)` from a stored token filename.

    ```{python}
    p = token_file('Me@Example.com', internal=True, desktop=True)
    assert token_name(p) == ('me@example.com', True, True)
    ```
    """
    stem,flags = Path(token_path).stem,{}
    for flag in ('desktop', 'internal'):
        if stem.endswith(f'-{flag}'): stem,flags[flag] = stem.removesuffix(f'-{flag}'),True
    account = unquote(stem.removeprefix('oauth-token-')) if stem.startswith('oauth-token-') else ''
    return account,flags.get('internal', False),flags.get('desktop', False)


def reauth_cmd(
    token_path:Path|str, # Stored token path to recreate
) -> str: # Shell-quoted `gclientid-auth` command string
    """Build the `gclientid-auth` shell command that recreates `token_path`.

    ```{python}
    assert reauth_cmd(token_file('me@example.com', desktop=True)) == 'gclientid-auth me@example.com --desktop'
    ```
    """
    account,internal,desktop = token_name(token_path)
    return shlex.join(['gclientid-auth', *([account] if account else []), *(['--internal'] if internal else []), *(['--desktop'] if desktop else [])])
