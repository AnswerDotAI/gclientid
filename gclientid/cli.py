"""High-level provisioning and account-authorization workflows behind `gclientid` and `gclientid-auth`.

Pass an email to `provision` to set up the client and authorize an account in one session. Use `authorize_account` for another account on the same client.

```python
client_path = await provision(authorize='me@example.com', desktop=True, cdp_chrome=True)
token_path = await authorize_account('other@example.com', desktop=True, cdp_chrome=True)
```

Commands raise `ValueError` for invalid flag combinations or missing email addresses, `PermissionError` when the credential directory is not writable, and `RuntimeError` for browser or Google Cloud Console failures.
"""
# - order: 2
# - title: Provisioning and CLI workflows

import argparse, json, tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastcdp import CDP
from fastcdp.ext import ExtCDP
from fastcore.basics import listify, store_attr
from fastcore.script import call_parse
from fastcore.xtras import mkdir_private

from .config import oauth_settings, output_dir, project_id
from .creds import client_file, oauth_creds, token_file
from .oauth import (CLOUD, MAX, REDIRECT_URIS, Preset, add_redirects, authorize_google, configure_app,
    _connect_browser, console_account, create_client, oauth_config, _client_config)
from .projects import enable_apis, ensure_project_ui, provision_project

__all__ = ['provision', 'authorize_account']

def _csv(value): return value.replace(',', ' ').split()
_ListArg = Annotated[list[str], dict(type=_csv, metavar='LIST')]
_CdpArg = Annotated[CDP, dict(help=argparse.SUPPRESS)]

def _check_output_writable(output):
    try:
        mkdir_private(output)
        with tempfile.TemporaryFile(dir=output): pass
    except OSError as e: raise PermissionError(f'Cannot write to output directory: {output}') from e


def _check_account(account, arg='account'):
    if not isinstance(account, str) or '@' not in account: raise ValueError(f'{arg} must be a Google account email')


class _Profile:
    def __init__(self, output, internal, desktop, preset, scopes, cdp_chrome, remote, open_browser, cdp=None, saved_scopes=True):
        if desktop and remote: raise ValueError('Desktop clients authorize locally; --remote needs the Web client')
        remote = remote or (not desktop and isinstance(cdp, ExtCDP))
        output = output_dir(output)
        _check_output_writable(output)
        store_attr('output,internal,desktop,remote,open_browser,cdp')
        self.path = client_file(internal, desktop, output)
        self.cfg = oauth_settings(output, internal=internal)
        self.cdp_chrome = cdp_chrome or self.cfg.get('browser') == 'cdp-chrome'
        self.preset = preset or self.cfg.get('preset') or 'google-apps'
        oauth_config(self.preset)
        self.scopes = [*(self.cfg.get('scopes', '') if saved_scopes else ()), *listify(scopes)]

    def project(self, requested, owner):
        project = requested or self.cfg.get('project') or (owner and project_id(owner, self.internal))
        if not project: return
        for desktop in (False, True):
            path = client_file(self.internal, desktop, self.output)
            if not path.exists(): continue
            client,_ = _client_config(json.loads(path.read_text()))
            if (saved := client['project_id']) != project:
                raise ValueError(f'{path} belongs to project {saved}, not {project}. Use a separate --output directory.')
        return project

    def save(self, authorize=None, **settings):
        if not authorize: self.cfg['preset'] = self.preset
        self.cfg.d.setdefault('reauth', 'true')
        self.cfg.d.update(settings, browser='cdp-chrome' if self.cdp_chrome else 'chrome')
        self.cfg.save()
        return self.cfg.config_file

    @asynccontextmanager
    async def browser(self):
        if self.cdp is not None:
            yield self.cdp
            return
        print(f'Connecting to {"CDP Chrome" if self.cdp_chrome else "Chrome"}...')
        cdp = await _connect_browser(default_browser=not self.cdp_chrome)
        try: yield cdp
        finally: await cdp.close()

    async def ensure_client(self, page, project, name, redirects):
        uris = [*REDIRECT_URIS, *listify(redirects)]
        if not self.path.exists():
            print(f'Creating the {"Desktop" if self.desktop else "Web"} OAuth client...')
            await create_client(page, project, self.path, name=name, desktop=self.desktop, redirects=uris)
        elif not self.desktop:
            print('Updating the Web OAuth client redirect URIs...')
            await add_redirects(page, self.path, uris)

    def token_path(self, account): return token_file(account, self.internal, self.desktop, self.output)

    async def authorize(self, account, cdp=None):
        print(f'Authorizing Google account for {self.preset}...')
        target = self.token_path(account)
        token = await authorize_google(self.path, target, self.preset, self.scopes, account, cdp, self.remote, self.open_browser)
        print(f'Account: {token["account"]}')
        print(f'Token: {target}')
        return target

    async def owner_creds(self, account, cdp):
        target = self.token_path(account)
        try: return await oauth_creds(target, scopes=CLOUD.scopes, reauth=False)
        except ValueError: pass
        print(f'Authorizing {account} for Google Cloud setup...')
        await authorize_google(self.path, target, 'cloud', [], account, cdp, self.remote, self.open_browser)
        return await oauth_creds(target, scopes=CLOUD.scopes, reauth=False)


async def provision(
    Project:str=None, # Google Cloud project ID; the saved one, else the owner's stable `gclientids-*` ID
    Name:str=None, # OAuth application and client name (saved, else gclientids)
    Output:Path=None, # Credential directory; `$XDG_CONFIG_HOME/gclientid` if omitted
    owner:str=None, # Existing Cloud account for project creation; otherwise bootstrap through Cloud Console
    preset:str=None, # Access preset for this grant, or the saved default when provisioning without --authorize
    scopes:_ListArg=None, # Additional OAuth scopes to declare and request on later grants (comma-separated)
    apis:_ListArg=None, # Additional Google API service names to enable (comma-separated)
    redirects:Annotated[list[str], dict(type=str, action='append', metavar='URI')]=None, # Additional Web redirect URI (repeatable)
    internal:bool=False, # Use the Internal-audience project and its separate `*-internal` credential files?
    desktop:bool=False, # Ensure the Desktop client instead of the Web client?
    accept_terms:bool=True, # Accept Google's API Services terms automatically?
    cdp_chrome:bool=False, # Use dedicated CDP Chrome instead of the configured browser?
    authorize:Annotated[str, dict(metavar='EMAIL')]=None, # Google account email to authorize after provisioning
    remote:bool=False, # Authorize through the appapis redirect instead of the local callback?
    open_browser:bool=True, # Open the appapis authorization URL in the default browser?
    cdp:_CdpArg=None, # Existing CDP or ExtCDP connection; connect to local Chrome if omitted
) -> Path: # Path to the saved OAuth client JSON file
    """Set up a Google OAuth client. Add --authorize EMAIL to authorize an account now.

    Safe to re-run: reuses an existing project and client, updates only missing redirect URIs or enabled APIs, saves settings to `config.ini` (or `config-internal.ini`), and returns the saved client JSON path.
    """
    if owner: _check_account(owner, '--owner')
    if internal and not owner: raise ValueError('--internal requires an --owner with cloud-platform access')
    if authorize is not None: _check_account(authorize, '--authorize')
    profile = _Profile(Output, internal, desktop, preset, scopes, cdp_chrome, remote, open_browser, cdp=cdp)
    name = Name or profile.cfg.get('name') or 'gclientids'
    project = profile.project(Project, owner)
    extra = Preset(profile.scopes, [*profile.cfg.get('apis', ''), *listify(apis)])
    declared = MAX + extra
    async with profile.browser() as cdp, await cdp.new_page() as page:
        email = owner or await console_account(page)
        if not project: project = profile.project(None, email)
        service = 'Resource Manager' if owner else 'Cloud Console'
        print(f'Ensuring Google Cloud project {project} through {service}...')
        if owner:
            domain = owner.rsplit('@', 1)[1] if internal else None
            await provision_project(owner, project, name=name, domain=domain, apis=declared.apis)
        else: await ensure_project_ui(page, project, name=name)
        print('Configuring the OAuth app...')
        await configure_app(page, project, name, declared.scopes, internal, email, accept_terms)
        await profile.ensure_client(page, project, name, redirects)
        if not owner:
            creds = await profile.owner_creds(email, cdp)
            print(f'Checking {len(declared.apis)} Google APIs through Service Usage...')
            await enable_apis(creds, project, declared.apis)
        config_path = profile.save(authorize, project=project, name=name, scopes=' '.join(extra.scopes),
            apis=' '.join(extra.apis), audience='internal' if internal else 'external')
        print(f'Project: {project}')
        print(f'Client: {profile.path}')
        print(f'Config: {config_path}')
        if authorize and (not profile.remote or profile.cdp is not None): await profile.authorize(authorize, cdp)
    if authorize and profile.remote and profile.cdp is None: await profile.authorize(authorize)
    return profile.path


async def authorize_account(
    account:str, # Google account email to authorize
    Output:Path=None, # Credential directory; `$XDG_CONFIG_HOME/gclientid` if omitted
    preset:str=None, # Scope preset; the saved default, else `google-apps`
    scopes:_ListArg=None, # Additional OAuth scopes for this grant (comma-separated)
    internal:bool=False, # Use the separately stored Internal OAuth client and token?
    desktop:bool=False, # Use the Desktop client and its token instead of the Web client?
    cdp_chrome:bool=False, # Use dedicated CDP Chrome instead of the configured browser?
    remote:bool=False, # Use appapis redirect instead of the local callback (Web clients only)?
    open_browser:bool=True, # Open the appapis authorization URL in the default browser?
    cdp:_CdpArg=None, # Existing CDP or ExtCDP connection; connect to local Chrome if omitted
    saved_scopes:bool=True, # Merge extra `scopes` saved in `config.ini`?
) -> Path: # Path to the saved authorized-user token JSON file
    "Authorize `account` with an existing OAuth client and save its refreshable token."
    _check_account(account)
    profile = _Profile(Output, internal, desktop, preset, scopes, cdp_chrome, remote, open_browser, cdp=cdp, saved_scopes=saved_scopes)
    if cdp is not None or profile.remote: return await profile.authorize(account, cdp)
    async with profile.browser() as cdp: return await profile.authorize(account, cdp)


main = call_parse(provision)
auth = call_parse(authorize_account)
