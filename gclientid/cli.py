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

import tempfile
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
    connect_browser, console_account, create_client)
from .projects import enable_apis, ensure_project_ui, provision_project

__all__ = ['provision', 'authorize_account']


def _check_output_writable(output):
    try:
        mkdir_private(output)
        with tempfile.TemporaryFile(dir=output): pass
    except OSError as e: raise PermissionError(f'Cannot write to output directory: {output}') from e


def _check_account(account, arg='--account'):
    if not isinstance(account, str) or '@' not in account: raise ValueError(f'{arg} must be a Google account email')


class _Profile:
    def __init__(self, output, internal, desktop, preset, scopes, cdp_chrome, remote, open_browser, cdp=None, saved_scopes=True):
        if desktop and remote: raise ValueError('Desktop clients authorize locally; --remote needs the Web client')
        remote = remote or (not desktop and isinstance(cdp, ExtCDP))
        output = output_dir(output)
        _check_output_writable(output)
        store_attr('output,internal,desktop,cdp_chrome,remote,open_browser,cdp')
        self.path = client_file(internal, desktop, output)
        self.cfg = oauth_settings(output, internal=internal)
        self.preset = preset or self.cfg.get('preset') or 'google-apps'
        self.scopes = [*(self.cfg.get('scopes', '') if saved_scopes else ()), *listify(scopes)]

    def save(self, **settings):
        self.cfg['browser'] = 'cdp-chrome' if self.cdp_chrome else 'chrome'
        for k,v in settings.items(): self.cfg[k] = v
        self.cfg.save()
        return self.cfg.config_file

    @asynccontextmanager
    async def console(self):
        if self.cdp is not None:
            page = await self.cdp.new_page()
            try: yield self.cdp,page
            finally: await page.close()
            return
        print(f'Connecting to {"CDP Chrome" if self.cdp_chrome else "Chrome"}...')
        cdp,page = await connect_browser(default_browser=not self.cdp_chrome)
        try: yield cdp,page
        finally:
            try: await page.close()
            finally: await cdp.close()

    async def ensure_client(self, page, project, name, redirects):
        uris = list(dict.fromkeys([*REDIRECT_URIS, *listify(redirects)]))
        if not self.path.exists():
            print(f'Creating the {"Desktop" if self.desktop else "Web"} OAuth client...')
            await create_client(page, project, self.path, name=name, desktop=self.desktop, redirects=uris)
        elif not self.desktop:
            print('Updating the Web OAuth client redirect URIs...')
            await add_redirects(page, self.path, uris)

    def token_path(self, account): return token_file(account, self.internal, self.desktop, self.output)

    async def authorize(self, account, cdp=None):
        target = self.token_path(account)
        token = await authorize_google(self.path, target, self.preset, self.scopes, account, cdp, self.remote, self.open_browser)
        return token,target

    async def owner_creds(self, account, cdp):
        target = self.token_path(account)
        try: return await oauth_creds(target, scopes=CLOUD.scopes, reauth=False)
        except ValueError: pass
        print(f'Authorizing {account} for Google Cloud setup...')
        await authorize_google(self.path, target, 'cloud', [], account, cdp, self.remote, self.open_browser)
        return await oauth_creds(target, scopes=CLOUD.scopes, reauth=False)


async def provision(
    project:str=None, # Google Cloud project ID; the saved one, else the owner's stable `gclientids-*` ID
    name:str='gclientids', # OAuth application and client name
    output:Path=None, # Credential directory; `$XDG_CONFIG_HOME/gclientid` if omitted
    owner:str=None, # Existing Cloud account for project creation; otherwise bootstrap through Cloud Console
    preset:str=None, # Default scope preset for later authorization; the saved one, else `google-apps`
    scopes=None, # Additional OAuth scopes to declare, beyond `max`
    apis=None, # Additional Google API service names to enable, beyond `max`
    redirects=None, # Additional Web client redirect URIs, beyond the defaults
    internal:bool=False, # Use the Internal-audience project and its separate `*-internal` credential files?
    desktop:bool=False, # Ensure the Desktop client instead of the Web client?
    accept_terms:bool=True, # Accept Google's API Services terms automatically?
    cdp_chrome:bool=False, # Use dedicated CDP Chrome instead of normal Chrome?
    authorize:str=None, # Google account email to authorize after provisioning
    remote:bool=False, # Authorize through the appapis redirect instead of the local callback?
    open_browser:bool=True, # Open the appapis authorization URL in the default browser?
    cdp:CDP=None, # Existing CDP or ExtCDP connection; connect to local Chrome if omitted
) -> Path: # Path to the saved OAuth client JSON file
    """Ensure the Cloud project, its APIs and OAuth app, and one client exist, then optionally authorize an account.

    Safe to re-run: reuses an existing project and client, updates only missing redirect URIs or enabled APIs, saves settings to `config.ini` (or `config-internal.ini`), and returns the saved client JSON path.
    """
    if owner: _check_account(owner, '--owner')
    if internal and not owner: raise ValueError('--internal requires an --owner with cloud-platform access')
    if authorize is not None: _check_account(authorize, '--authorize')
    profile = _Profile(output, internal, desktop, preset, scopes, cdp_chrome, remote, open_browser, cdp=cdp)
    extra = Preset(profile.scopes, [*profile.cfg.get('apis', ''), *listify(apis)])
    declared = MAX + extra
    path = profile.path
    async with profile.console() as (cdp,page):
        email = owner or await console_account(page)
        project = project or profile.cfg.get('project') or project_id(email, internal)
        if owner:
            print(f'Ensuring Google Cloud project {project} through Resource Manager...')
            await provision_project(owner, project, name=name, domain=owner.rsplit('@', 1)[1] if internal else None, apis=declared.apis)
        else:
            print(f'Ensuring Google Cloud project {project} through Cloud Console...')
            await ensure_project_ui(page, project, name=name)
        print('Configuring the OAuth app...')
        await configure_app(page, project, name, declared.scopes, internal, email, accept_terms)
        await profile.ensure_client(page, project, name, redirects)
        if not owner:
            creds = await profile.owner_creds(email, cdp)
            print(f'Checking {len(declared.apis)} Google APIs through Service Usage...')
            await enable_apis(creds, project, declared.apis)
        config_path = profile.save(project=project, name=name, preset=profile.preset, scopes=' '.join(extra.scopes),
            apis=' '.join(extra.apis), audience='internal' if internal else 'external', reauth='true')
        if authorize: print('Authorizing Google account...')
        if authorize and (not profile.remote or profile.cdp is not None): token,tpath = await profile.authorize(authorize, cdp)
    if authorize and profile.remote and profile.cdp is None: token,tpath = await profile.authorize(authorize)
    print(f'Project: {project}')
    print(f'Client: {path}')
    print(f'Config: {config_path}')
    if authorize:
        print(f'Account: {token["account"]}')
        print(f'Token: {tpath}')
    return path


async def authorize_account(
    account:str, # Google account email to authorize
    output:Path=None, # Credential directory; `$XDG_CONFIG_HOME/gclientid` if omitted
    preset:str=None, # Scope preset; the saved default, else `google-apps`
    scopes=None, # Additional OAuth scopes
    internal:bool=False, # Use the separately stored Internal OAuth client and token?
    desktop:bool=False, # Use the Desktop client and its token instead of the Web client?
    cdp_chrome:bool=False, # Use dedicated CDP Chrome instead of normal Chrome?
    remote:bool=False, # Use appapis redirect instead of the local callback (Web clients only)?
    open_browser:bool=True, # Open the appapis authorization URL in the default browser?
    cdp:CDP=None, # Existing CDP or ExtCDP connection; connect to local Chrome if omitted
    saved_scopes:bool=True, # Merge extra `scopes` saved in `config.ini`?
) -> Path: # Path to the saved authorized-user token JSON file
    "Authorize `account` with an existing OAuth client and save its refreshable token."
    _check_account(account)
    profile = _Profile(output, internal, desktop, preset, scopes, cdp_chrome, remote, open_browser, cdp=cdp, saved_scopes=saved_scopes)
    if profile.cfg.config_file.exists() and cdp is None: profile.save()
    print(f'Authorizing Google account for {profile.preset}...')
    if cdp is not None or profile.remote: token,tpath = await profile.authorize(account, cdp)
    else:
        async with profile.console() as (cdp,_): token,tpath = await profile.authorize(account, cdp)
    print(f'Account: {token["account"]}')
    print(f'Token: {tpath}')
    return tpath


@call_parse
async def main(
    Project:str=None, # Google Cloud project ID; the saved one, else the owner's stable `gclientids-*` ID
    Name:str='gclientids', # OAuth application and client name
    Output:Path=None, # Credential directory; $XDG_CONFIG_HOME/gclientid if omitted
    owner:str=None, # Existing Cloud account for project creation; otherwise bootstrap through Cloud Console
    preset:str=None, # Default scope preset: google-apps, cloud, colab, workspace-addon, developer, workspace-admin, max, or gmail
    scope:Annotated[str, dict(action='append')]=None, # Additional OAuth scope to declare; may be repeated
    api:Annotated[str, dict(action='append')]=None, # Additional Google API service name to enable; may be repeated
    redirect:Annotated[str, dict(action='append')]=None, # Additional Web client redirect URI; may be repeated
    internal:bool=False, # Use the Internal-audience project and separate *-internal credential files?
    desktop:bool=False, # Ensure the Desktop client instead of the Web client?
    accept_terms:bool=True, # Accept Google's API Services terms automatically?
    cdp_chrome:bool=False, # Use dedicated CDP Chrome instead of normal Chrome?
    authorize:Annotated[str, dict(metavar='EMAIL')]=None, # Google account to authorize after provisioning
    remote:bool=False, # Authorize through appapis copy/paste instead of the local callback?
    open_browser:bool=True, # Open the appapis authorization URL in the default browser?
):
    "Ensure a Google Cloud project, its OAuth app, and a Web or Desktop OAuth client"
    await provision(Project, Name, Output, owner, preset, scope, api, redirect, internal, desktop, accept_terms,
        cdp_chrome, authorize, remote, open_browser)


@call_parse
async def auth(
    Account:str, # Google account email to authorize
    Output:Path=None, # Credential directory; $XDG_CONFIG_HOME/gclientid if omitted
    preset:str=None, # Scope preset; defaults to the provisioned setting or google-apps
    scope:Annotated[str, dict(action='append')]=None, # Additional OAuth scope; may be repeated
    internal:bool=False, # Use the separately stored Internal OAuth client and token?
    desktop:bool=False, # Use the Desktop client and its token instead of the Web client?
    cdp_chrome:bool=False, # Use dedicated CDP Chrome instead of normal Chrome?
    remote:bool=False, # Use appapis copy/paste instead of the local callback (Web clients only)?
    open_browser:bool=True, # Open the appapis authorization URL in the default browser?
):
    "Authorize a Google account using an existing OAuth client"
    await authorize_account(Account, Output, preset, scope, internal, desktop, cdp_chrome, remote, open_browser)
