"""Load, refresh, re-authorize, and revoke stored Google OAuth tokens.

`gclientid` stores OAuth client and authorized-user token JSON files under `$XDG_CONFIG_HOME/gclientid/` (normally `~/.config/gclientid/`). Call `oauth_creds` to load and transparently refresh a stored token without blocking the asyncio event loop, `refresh_creds` to refresh an existing `Credentials` object, `reauthorize` to re-run browser consent when scopes are missing or a refresh fails, and `logout` to revoke and delete a token.

```python
creds = await oauth_creds(account='me@example.com', scopes=['https://www.googleapis.com/auth/drive'])
```

Token functions raise `ValueError` for ambiguous or missing selectors, missing or invalid tokens when `reauth` is disabled, unrecoverable refresh failures, or non-`gclientid` filenames passed to `reauthorize`, and `google.auth.exceptions.TransportError` or `httpx2.HTTPError` on network failures.
"""
# - order: 1
# - title: Credentials and authorization

import asyncio, json, shlex, tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, unquote

import httpx2
from fastcore.basics import ifnone, listify, store_attr
from fastcore.xtras import atomic_save, mkdir_private
from google.auth import transport
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from pyskills.core import allow

from .config import oauth_settings, output_dir, project_id
from .oauth import CLOUD, Preset, _connect_browser, _granted_scopes, _missing_scopes, _read_client, authorize_google, oauth_config

__all__ = ['authorize_account', 'oauth_creds', 'refresh_creds', 'reauthorize', 'logout', 'token_has_scopes',
           'token_file', 'client_file', 'token_name', 'reauth_cmd']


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


def _suffix(internal, desktop): return ('-internal' if internal else '') + ('-desktop' if desktop else '')


def _token_path(token_path, account, internal, desktop):
    if account and token_path: raise ValueError('Pass either `account` or `token_path`, not both')
    if not account and not token_path: raise ValueError('Pass `account` or `token_path`')
    return Path(token_path).expanduser() if token_path else token_file(account, internal, desktop)


def _save_creds(creds, token_path):
    "Write `creds` back over the token file, keeping the verified `account`"
    token_path = Path(token_path).expanduser()
    existing = json.loads(token_path.read_text()) if token_path.exists() else {}
    data = {**existing, **json.loads(creds.to_json())}
    if existing.get('account'): data['account'] = existing['account']
    with atomic_save(token_path, 'w', private=True) as f: f.write(json.dumps(data))
    creds.token_path = token_path
    return creds


def _csv(value): return value.replace(',', ' ').split()
_ListArg = Annotated[list[str], dict(type=_csv, metavar='LIST')]

def _check_output_writable(output):
    try:
        mkdir_private(output)
        with tempfile.TemporaryFile(dir=output): pass
    except OSError as e: raise PermissionError(f'Cannot write to output directory: {output}') from e


def _check_account(account, arg='account'):
    if not isinstance(account, str) or '@' not in account: raise ValueError(f'{arg} must be a Google account email')


class _Profile:
    def __init__(self, output, internal, desktop, preset, scopes, cdp_chrome, remote, open_browser, apis=None):
        if desktop and remote: raise ValueError('Desktop clients authorize locally; --remote needs the Web client')
        output = output_dir(output)
        _check_output_writable(output)
        store_attr('output,internal,desktop,remote,open_browser')
        self.path = client_file(internal, desktop, output)
        self.cfg = oauth_settings(output, internal=internal)
        self.cdp_chrome = cdp_chrome or self.cfg.get('browser') == 'cdp-chrome'
        self.preset = preset or self.cfg.get('preset') or 'google-apps'
        oauth_config(self.preset)
        self.extra = Preset(self.cfg.get('scopes', ''), self.cfg.get('apis', '')) + Preset(listify(scopes), listify(apis))

    def project(self, requested, owner):
        project = requested or self.cfg.get('project') or (owner and project_id(owner, self.internal))
        if not project: return
        for desktop in (False, True):
            path = client_file(self.internal, desktop, self.output)
            if path.exists(): _read_client(path, project, desktop)
        return project

    def save(self, project, name, authorize):
        if not authorize: self.cfg['preset'] = self.preset
        self.cfg.d.setdefault('reauth', 'true')
        self.cfg.d.update(project=project, name=name, browser='cdp-chrome' if self.cdp_chrome else 'chrome',
            scopes=' '.join(self.extra.scopes), apis=' '.join(self.extra.apis), audience='internal' if self.internal else 'external')
        self.cfg.save()
        return self.cfg.config_file

    @asynccontextmanager
    async def browser(self):
        print(f'Connecting to {"CDP Chrome" if self.cdp_chrome else "Chrome"}...')
        cdp = await _connect_browser(default_browser=not self.cdp_chrome)
        try: yield cdp
        finally: await cdp.close()

    def token_path(self, account): return token_file(account, self.internal, self.desktop, self.output)

    async def authorize(self, account, cdp=None, *, setup=False):
        preset,scopes = ('cloud', ()) if setup else (self.preset, self.extra.scopes)
        print(f'Authorizing Google account for {preset}...')
        target = self.token_path(account)
        token = await authorize_google(self.path, target, preset, scopes, account, cdp, self.remote, self.open_browser)
        print(f'Account: {token["account"]}\nToken: {target}')
        return target

    async def owner_creds(self, account, cdp):
        target = self.token_path(account)
        try: return await oauth_creds(target, scopes=CLOUD.scopes, reauth=False)
        except ValueError: pass
        await self.authorize(account, cdp, setup=True)
        return await oauth_creds(target, scopes=CLOUD.scopes, reauth=False)


async def authorize_account(
    account:str, # Google account email to authorize
    Output:Path=None, # Credential directory; `$XDG_CONFIG_HOME/gclientid` if omitted
    preset:str=None, # Scope preset; the saved default, else `google-apps`
    scopes:_ListArg=None, # Additional OAuth scopes for this grant (comma-separated)
    internal:bool=False, # Use the separately stored Internal OAuth client and token?
    desktop:bool=False, # Use the Desktop client and its token instead of the Web client?
    cdp_chrome:bool=False, # Use dedicated CDP Chrome instead of the configured browser?
    remote:bool=False, # Use appapis copy/paste instead of the local callback (Web clients only)?
    open_browser:bool=True, # Open the appapis authorization URL in the default browser?
) -> Path: # Path to the saved authorized-user token JSON file
    "Authorize `account` with an existing OAuth client and save its refreshable token."
    _check_account(account)
    profile = _Profile(Output, internal, desktop, preset, scopes, cdp_chrome, remote, open_browser)
    if remote: return await profile.authorize(account)
    async with profile.browser() as cdp: return await profile.authorize(account, cdp)


class _Reauth:
    "One authorization request, either run in the configured browser or shown as a command."
    def __init__(self, token_path, scopes, reason='Cannot re-authorize'):
        if not token_path: raise ValueError(f'{reason}; obtain fresh credentials or supply a token path')
        path = Path(token_path).expanduser()
        self.account,internal,desktop = token_name(path)
        if not self.account: raise ValueError(f'{reason}; replace {path} with a fresh token or pass a gclientid token file')
        self.output,self.required,self.reason = path.parent,scopes,reason
        granted = _granted_scopes(json.loads(path.read_text())) if path.exists() else ()
        self.scopes = list(dict.fromkeys([*granted, *(scopes or ())]))
        self.preset = 'identity' if self.scopes else None
        cfg = oauth_settings(self.output, internal=internal)
        self.flags = dict(internal=internal, desktop=desktop, cdp_chrome=cfg.get('browser')=='cdp-chrome')
        self.enabled = cfg.get('reauth')=='true'

    def command(self):
        args = ['gclientid-auth', self.account]
        args.extend('--'+k.replace('_','-') for k,v in self.flags.items() if v)
        if self.output != output_dir(): args.extend(['--output', str(self.output)])
        if self.scopes: args.extend(['--preset', self.preset, '--scopes', ','.join(self.scopes)])
        return shlex.join(args)

    async def run(self, reauth):
        if not ifnone(reauth, self.enabled): raise ValueError(f'{self.reason}; run `{self.command()}` to reauthorize')
        path = await authorize_account(self.account, self.output, preset=self.preset, scopes=self.scopes, **self.flags)
        return await oauth_creds(path, scopes=self.required, reauth=False)


"""## Loading, refreshing, and revoking tokens"""


@allow
async def oauth_creds(
    token_path:Path|str|None=None, # Explicit authorized-user token JSON path (mutually exclusive with `account`)
    scopes:list[str]|tuple[str, ...]|None=None, # Required OAuth scopes; `None` accepts whatever scopes the token already holds
    account:str|None=None, # Google account email whose stored token to load (mutually exclusive with `token_path`)
    internal:bool=False, # Select the Internal-audience token when loading by `account`?
    desktop:bool=False, # Select the Desktop-client token when loading by `account`?
    reauth:bool|None=None, # Run `gclientid-auth` on missing/insufficient/expired tokens (`None` follows store `reauth` config)
) -> Credentials: # Valid `google.oauth2.credentials.Credentials` with `.token_path` and `.required_scopes` attached
    """Load OAuth credentials from `token_path` or from the stored token for `account`.

    Refreshes expired tokens asynchronously via `refresh_creds` and writes updated tokens back to disk. When `reauth` is enabled (or `None` with `reauth = true` in the store config), missing tokens, missing `scopes`, or rejected refreshes trigger one browser `reauthorize` pass.

    `@allow` is applied at definition so every imported copy is the sandbox-tracked wrapper: an expired token is refreshed on a worker thread, where only a tracked call's context survives the audit.
    """
    path = _token_path(token_path, account, internal, desktop)
    saved = json.loads(path.read_text()) if path.exists() else None
    missing = _missing_scopes(saved, scopes) if saved is not None else []
    if saved is not None and not missing:
        creds = Credentials.from_authorized_user_info(saved)
        creds.token_path, creds.required_scopes = path, scopes
        if creds.valid: return creds
        if creds.expired and creds.refresh_token: return await refresh_creds(creds, reauth=reauth)
    detail = f' lacks scopes {", ".join(missing)}' if missing else ' is missing or invalid'
    return await _Reauth(path, scopes, f'Token {path}{detail}').run(reauth)


async def refresh_creds(
    creds:Credentials, # Existing `google.oauth2.credentials.Credentials` instance to refresh
    token_path:Path|str|None=None, # Destination token JSON file; defaults to `creds.token_path`
    reauth:bool|None=None, # Run `reauthorize` when Google rejects the refresh (`None` follows store config)
) -> Credentials: # Refreshed `Credentials` saved to `token_path` when set
    """Refresh `creds` on a worker thread and persist the updated token to `token_path`.

    When Google rejects the refresh with `RefreshError` and `reauth` is enabled, calls `reauthorize` once with the scopes required by `oauth_creds`.
    """
    token_path = ifnone(token_path, getattr(creds, 'token_path', None))
    try: await asyncio.to_thread(creds.refresh, _HttpxRequest())
    except RefreshError as e:
        reason = 'Token refresh failed'
        if 'Reauthentication is needed' in str(e):
            reason = 'Google Cloud session expired' + (f' for {creds.account}' if creds.account else '')
        return await _Reauth(token_path, getattr(creds, 'required_scopes', None), reason).run(reauth)
    if token_path: _save_creds(creds, token_path)
    return creds


async def reauthorize(token_path:Path|str, scopes:list[str]|tuple[str, ...]|None=None) -> Credentials:
    "Run the stored token's `gclientid-auth` workflow in the configured browser, adding `scopes`, and return fresh credentials."
    return await _Reauth(token_path, scopes).run(True)


async def logout(
    token_path:Path|str|None=None, # Explicit token JSON path (mutually exclusive with `account`)
    account:str|None=None, # Google account email whose stored token to revoke (mutually exclusive with `token_path`)
    internal:bool=False, # Select the Internal-audience token when revoking by `account`?
    desktop:bool=False, # Select the Desktop-client token when revoking by `account`?
) -> None:
    "Revoke the token with Google and delete its local file; no-op if the file does not exist."
    path = _token_path(token_path, account, internal, desktop)
    if not path.exists(): return
    tok = json.loads(path.read_text())
    tok = tok.get('refresh_token') or tok.get('token')
    if tok:
        async with httpx2.AsyncClient(timeout=10) as c:
            r = await c.post('https://oauth2.googleapis.com/revoke', data={'token': tok})
            if r.status_code != 400: r.raise_for_status()
    path.unlink()


def token_has_scopes(token_path:Path|str, scopes:list[str]|tuple[str, ...]|None) -> bool:
    "Return whether the authorized-user token file at `token_path` exists and includes all of `scopes` (`None` matches any existing token)."
    token_path = Path(token_path).expanduser()
    if not token_path.exists(): return False
    return scopes is None or not _missing_scopes(json.loads(token_path.read_text()), scopes)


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


def token_name(token_path:Path|str) -> tuple[str, bool, bool]:
    """Decode `(account, internal, desktop)` from a stored token filename (`account` is `''` if it does not match `oauth-token-*`).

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


def reauth_cmd(token_path:Path|str, scopes:list[str]|tuple[str, ...]|None=None) -> str:
    """Build the `gclientid-auth` command for this token and the required scopes.

    ```{python}
    cmd = reauth_cmd(token_file('me@example.com', desktop=True))
    assert cmd.startswith('gclientid-auth me@example.com --desktop')
    ```
    """
    return _Reauth(token_path, scopes).command()
