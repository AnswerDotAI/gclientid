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

from pathlib import Path
from typing import Annotated

from fastcore.script import call_parse

from .creds import _check_account, _ListArg, _Profile, authorize_account
from .oauth import MAX, ConsoleProject, console_account
from .projects import enable_apis, provision_project

__all__ = ['provision']

async def provision(
    Project:str=None, # Google Cloud project ID; the saved one, else the owner's stable `gclientids-*` ID
    Name:str=None, # OAuth application and client name (saved, else gclientids)
    Output:Path=None, # Credential directory; `$XDG_CONFIG_HOME/gclientid` if omitted
    owner:str=None, # Signed-in owner with a Cloud token in the default store; omit to bootstrap through Cloud Console
    preset:str=None, # Access preset for this grant, or the saved default when provisioning without --authorize
    scopes:_ListArg=None, # Additional OAuth scopes to declare and request on later grants (comma-separated)
    apis:_ListArg=None, # Additional Google API service names to enable (comma-separated)
    redirects:Annotated[list[str], dict(type=str, action='append', metavar='URI')]=None, # Additional Web redirect URI (repeatable)
    internal:bool=False, # Use the Internal-audience project and its separate `*-internal` credential files?
    desktop:bool=False, # Ensure the Desktop client instead of the Web client?
    accept_terms:bool=True, # Accept Google's API Services terms automatically?
    cdp_chrome:bool=False, # Use dedicated CDP Chrome instead of the configured browser?
    authorize:Annotated[str, dict(metavar='EMAIL')]=None, # Google account email to authorize after provisioning
    remote:bool=False, # Authorize through appapis copy/paste instead of the local callback?
    open_browser:bool=True, # Open the appapis authorization URL in the default browser?
) -> Path: # Path to the saved OAuth client JSON file
    """Set up a Google OAuth client. Add --authorize EMAIL to authorize an account now.

    Safe to re-run: reuses an existing project and client, updates only missing redirect URIs or enabled APIs, saves settings to `config.ini` (or `config-internal.ini`), and returns the saved client JSON path.
    """
    if owner: _check_account(owner, '--owner')
    if internal and not owner: raise ValueError('--internal requires an --owner with cloud-platform access')
    if authorize is not None: _check_account(authorize, '--authorize')
    profile = _Profile(Output, internal, desktop, preset, scopes, cdp_chrome, remote, open_browser, apis)
    name = Name or profile.cfg.get('name') or 'gclientids'
    project = profile.project(Project, owner)
    declared = MAX + profile.extra
    async with profile.browser() as cdp, await cdp.new_page() as page:
        email = await console_account(page)
        if owner and owner.casefold() != email.casefold():
            raise ValueError(f'Cloud Console is signed in as {email}, not --owner {owner}')
        if not project: project = profile.project(None, email)
        service = 'Resource Manager' if owner else 'Cloud Console'
        print(f'Ensuring Google Cloud project {project} through {service}...')
        if owner:
            domain = owner.rsplit('@', 1)[1] if internal else None
            await provision_project(owner, project, name=name, domain=domain, apis=declared.apis)
        else: await ConsoleProject(page, project, timeout=30).ensure_project_ui(name)
        print('Configuring the OAuth app...')
        console = ConsoleProject(page, project)
        await console.configure_app(declared.scopes, internal, name=name, support_email=email, accept_terms=accept_terms)
        await console.ensure_client(profile.path, name, desktop, redirects)
        if not owner:
            creds = await profile.owner_creds(email, cdp)
            print(f'Checking {len(declared.apis)} Google APIs through Service Usage...')
            await enable_apis(creds, project, declared.apis)
        config_path = profile.save(project, name, authorize)
        print(f'Project: {project}')
        print(f'Client: {profile.path}')
        print(f'Config: {config_path}')
        if authorize and not remote: await profile.authorize(authorize, cdp)
    if authorize and remote: await profile.authorize(authorize)
    return profile.path


main = call_parse(provision)
auth = call_parse(authorize_account)
