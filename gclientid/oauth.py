"""OAuth scope presets, Cloud Console app/client automation, and PKCE authorization for `gclientid`.

Use `ConsoleProject` in a signed-in Chrome tab to configure an External or Internal OAuth app, create a Web or Desktop client and register redirect URIs. Use `authorize_google` for local or remote account authorization.

```python
from gclientid import client_file
cdp, page = await connect_browser()
project = ConsoleProject(page, project_id)
await project.configure_app(internal=True, support_email='me@example.com')
client_path = await project.ensure_client(client_file(internal=True), redirects=['http://localhost:3000/redirect'])
```

Functions raise `ValueError` for unknown presets, a saved client from another project, Desktop redirect registration, or ambiguous account matches, `FileExistsError` when `create_client` targets an existing path, and `RuntimeError` for Chrome debugging, Console UI, or Google OAuth errors.
"""
# - order: 3
# - title: Presets and Console OAuth setup

import asyncio, base64, hashlib, json, re, secrets, webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx2
from fastcdp import AXNode, CDP, Page
from fastcore.aio import wait_until
from fastcore.basics import listify, store_attr
from fastcore.meta import delegates
from fastcore.xtras import atomic_save

__all__ = [
    'Preset', 'IDENTITY', 'GMAIL', 'GOOGLE_APPS', 'CLOUD', 'WORKSPACE_ADDON', 'WORKSPACE_ADMIN', 'COLAB', 'MAX',
    'PRESETS', 'DEV_REDIRECT_URIS', 'REDIRECT_URIS', 'oauth_config', 'connect_browser', 'wait_saved',
    'signin_challenge', 'wait_signin', 'wait_google', 'wait_ax', 'console_form', 'console_account', 'ConsoleProject',
    'redirect_values', 'add_redirect_fields', 'domain_values', 'authorize_google',
]


GMAIL_SCOPE = 'https://mail.google.com/'
AUTH_SCOPE = 'https://www.googleapis.com/auth/'
def _auth_scopes(names): return tuple(f'{AUTH_SCOPE}{o}' for o in names.split())
def _apis(names): return tuple(f'{o}.googleapis.com' for o in names.split())


"""## Presets

`Preset` pairs OAuth scopes with the Google APIs they require, and `+` unions two presets in order. Built-in presets (`IDENTITY`, `GMAIL`, `GOOGLE_APPS`, `CLOUD`, `WORKSPACE_ADDON`, `WORKSPACE_ADMIN`, `COLAB`, `MAX`) are indexed by name in `PRESETS`.
"""


class Preset:
    "OAuth scopes and the Google APIs they require; `+` unions two presets in order."
    def __init__(
        self,
        scopes:tuple[str, ...]|list[str]=(), # OAuth scope URLs
        apis:tuple[str, ...]|list[str]=(),   # Google API service names (e.g. `'gmail.googleapis.com'`)
    ): self.scopes,self.apis = tuple(dict.fromkeys(scopes)),tuple(dict.fromkeys(apis))
    def __add__(self, o): return Preset(self.scopes + o.scopes, self.apis + o.apis)
    def __repr__(self): return f'Preset(scopes={len(self.scopes)}, apis={len(self.apis)})'


IDENTITY = Preset(('openid', *_auth_scopes('userinfo.email userinfo.profile')))
GMAIL = IDENTITY + Preset((GMAIL_SCOPE,), _apis('gmail'))
GOOGLE_APPS = GMAIL + Preset(_auth_scopes('drive calendar contacts contacts.other.readonly directory.readonly tasks'),
    _apis('drive calendar-json people tasks docs sheets slides'))
CLOUD = Preset(_auth_scopes('cloud-platform'), _apis('cloudresourcemanager serviceusage iam'))
WORKSPACE_ADDON = IDENTITY + CLOUD + Preset(apis=_apis('gsuiteaddons'))
WORKSPACE_ADMIN = Preset(_auth_scopes('admin.directory.user admin.directory.group admin.directory.orgunit admin.directory.domain '
    'admin.directory.resource.calendar admin.directory.rolemanagement admin.reports.audit.readonly admin.reports.usage.readonly apps.licensing'),
    _apis('admin licensing'))
COLAB = IDENTITY + Preset(_auth_scopes('colaboratory'), _apis('colaboratory'))
MAX = GOOGLE_APPS + CLOUD + WORKSPACE_ADMIN + COLAB + WORKSPACE_ADDON
PRESETS = {'identity': IDENTITY, 'cloud': IDENTITY + CLOUD, 'colab': COLAB, 'gmail': GMAIL, 'workspace-addon': WORKSPACE_ADDON,
    'google-apps': GOOGLE_APPS, 'developer': GOOGLE_APPS + CLOUD, 'workspace-admin': GOOGLE_APPS + WORKSPACE_ADMIN, 'max': MAX}


def oauth_config(
    preset:str='google-apps', # Built-in preset name from `PRESETS`
    scopes:list[str]|tuple[str, ...]|str|None=None, # Extra OAuth scopes to append
    apis:list[str]|tuple[str, ...]|str|None=None, # Extra Google API service names to append
) -> Preset: # Deduplicated `Preset` combining the named preset and any additions
    """Resolve a named preset from `PRESETS` plus any extra `scopes` and `apis`.

    ```{python}
    cfg = oauth_config('gmail', scopes=['https://www.googleapis.com/auth/drive.readonly'])
    assert 'https://mail.google.com/' in cfg.scopes and 'gmail.googleapis.com' in cfg.apis
    ```
    """
    if preset not in PRESETS: raise ValueError(f'Unknown preset {preset!r}; choose from {", ".join(PRESETS)}')
    return PRESETS[preset] + Preset(listify(scopes), listify(apis))


CREATE_URL = 'https://console.cloud.google.com/projectcreate'
HOME_URL = 'https://answerdotai.github.io/gclientid/'
PRIVACY_URL = f'{HOME_URL}privacy/'
DOMAIN = 'answerdotai.github.io'
AUTH_URI = 'https://accounts.google.com/o/oauth2/auth'
TOKEN_URI = 'https://oauth2.googleapis.com/token'
CERT_URI = 'https://www.googleapis.com/oauth2/v1/certs'
LOCAL_PORT = 53682
LOCAL_REDIRECT_URI = f'http://127.0.0.1:{LOCAL_PORT}/'
REMOTE_REDIRECT_URI = 'https://oauth.appapis.org/redirect'
DEV_PORTS = (5001, 5002, 8000, 8080)
DEV_REDIRECT_URIS = tuple(f'http://{h}:{p}/redirect' for p in DEV_PORTS for h in ('localhost', '127.0.0.1'))
REDIRECT_URIS = (LOCAL_REDIRECT_URI, REMOTE_REDIRECT_URI, *DEV_REDIRECT_URIS)
DESKTOP_REDIRECT_URIS = ('http://localhost',)
MANAGED_PROFILE_NOTICE = 'chrome://managed-user-profile-notice/'
SIGNIN_CHALLENGE = r"location.hostname === 'accounts.google.com' && /\/challenge\/|\/signin\/confirmidentifier/.test(location.pathname)"


"""## Cloud Console OAuth setup"""

async def _connect_browser(default_browser, **kwargs):
    try: return await (CDP.connect(**kwargs) if default_browser else CDP.remote())
    except FileNotFoundError: raise RuntimeError('Enable Allow remote debugging in chrome://inspect/#remote-debugging, then retry') from None

async def connect_browser(
    default_browser:bool=True, # Use normal Chrome instead of CDP Chrome?
    timeout:int=60, # Seconds to wait for normal Chrome's approval
) -> tuple[CDP, Page]:
    "Connect to Chrome and return its connection and a new page"
    cdp = await _connect_browser(default_browser, timeout=timeout)
    return cdp, await cdp.new_page()


def _write_json(path:str|Path, data:dict) -> Path:
    "Write private JSON and return its path"
    path = Path(path)
    with atomic_save(path, 'w', private=True) as f: f.write(json.dumps(data, indent=2) + '\n')
    return path


def _authorized_user(token, client, previous_refresh):
    "Convert an OAuth token response to google-auth authorized-user JSON"
    refresh = token.get('refresh_token') or previous_refresh
    if not refresh: raise RuntimeError('Google did not return a refresh token after explicit consent')
    expiry = datetime.now(timezone.utc) + timedelta(seconds=token['expires_in'])
    return dict(token=token['access_token'], refresh_token=refresh, token_uri=client['token_uri'],
        client_id=client['client_id'], client_secret=client['client_secret'], scopes=token['scope'].split(),
        expiry=expiry.replace(tzinfo=None).isoformat() + 'Z', account=token['account'])


async def wait_saved(
    page:Page, # Signed-in Google Cloud Console page
    timeout:int=10, # Seconds to wait for the Save action to settle
    label:str='Console', # Setting name used in the error message on failure
):
    "Wait for a Console Save action to settle, raising on a visible Error dialog."
    await wait_google(page, r'''(() => {
        const save = [...document.querySelectorAll('main button')].find(x => x.textContent.trim() === 'Save');
        const err = [...document.querySelectorAll('[role="dialog"]')].some(x => /error/i.test(x.textContent));
        return err || !save || save.disabled || save.getAttribute('aria-disabled') === 'true';
        })()''', timeout=timeout)
    if (await page.ax_tree()).find('dialog', 'Error dialog'): raise RuntimeError(f'Google rejected the {label} settings')


def signin_challenge(node:AXNode) -> bool:
    "Return whether `node` has a Google sign-in challenge or identity-confirmation URL."
    url = urlparse(node.props.get('url', ''))
    return url.hostname == 'accounts.google.com' and ('/challenge/' in url.path or '/signin/confirmidentifier' in url.path)


async def wait_signin(page:Page, timeout:int=600):
    "Bring `page` forward and wait for the user to finish a Google sign-in or passkey challenge."
    print('Google sign-in/passkey required. Complete verification in Chrome; waiting for you...')
    await page.Page.bringToFront()
    await page.wait_for(f'!({SIGNIN_CHALLENGE})', timeout=timeout)


async def wait_google(page:Page, expr:str, timeout:int=10):
    "Wait for JS `expr` to become truthy on a Google page, pausing for any sign-in challenge."
    probe = f'({SIGNIN_CHALLENGE}) ? {{signin:true}} : (v => v && ({{value:v}}))(await ({expr}))'
    while True:
        state = await page.wait_for(probe, timeout=timeout)
        if 'value' in state: return state['value']
        await wait_signin(page)


@delegates(AXNode.find)
async def wait_ax(
    page:Page, # Google Cloud Console or Google account page
    role:str=None, # Accessibility role to match
    name:str|re.Pattern=None, # Exact accessible name or compiled regex
    timeout:int=10, # Seconds to wait before raising `TimeoutError`
    **kwargs
) -> AXNode:
    "Poll `page.ax_tree()` until a node matches `AXNode.find`, pausing for any sign-in challenge; returns the fresh tree."
    tree,_ = await _wait_match(page, role, name, timeout, **kwargs)
    return tree


async def _wait_match(page, role, name, timeout, *, form=False, **kwargs):
    async def ready():
        tree = await page.ax_tree()
        if not tree: return
        if signin_challenge(tree): return tree,None
        scope = console_form(tree) if form else tree
        if scope and (node := scope.find(role, name, **kwargs)): return tree,node
    while True:
        await asyncio.sleep(0.1)
        tree,node = await wait_until(ready, f'ax node role={role!r} name={name!r}', timeout)
        if node: return tree,node
        await wait_signin(page)


def console_form(tree:AXNode):
    "Return the main Cloud Console `<form>` node inside `<main>`, skipping the top-banner search form."
    return tree.find('form', within='main')


async def console_account(page:Page, timeout:int=10) -> str:
    "Return the email of the Google account signed into the Cloud Console."
    await page.goto('https://console.cloud.google.com/welcome', timeout=timeout)
    _,account = await _wait_match(page, 'button', re.compile('Account:'), timeout)
    return account.name.rsplit('(', 1)[1].rstrip(')')


def _missing(requested, current=()):
    "New redirect URIs, scopes or API names, once each in request order."
    return [v for v in dict.fromkeys(listify(requested)) if v not in current]

def _redirect_group(tree): return tree.find('group', 'Authorized redirect URIs')
def redirect_values(tree:AXNode) -> list[str]:
    "Return the redirect URI values shown in a Web client form's `Authorized redirect URIs` group."
    return [n.value for n in _redirect_group(tree).find_all('textbox') if n.value]


async def add_redirect_fields(
    page:Page, # Signed-in Google Cloud Console page on a Web client create or edit form
    uris:list[str]|tuple[str, ...]|str, # One or more redirect URIs to append
    tree:AXNode=None, # Current accessibility tree; fetched if None
    timeout:int=10, # Seconds to wait for each new field to appear
) -> AXNode:
    "Append each URI as a new redirect field on an open Web client form without saving; returns the fresh tree."
    if tree is None: tree = await page.ax_tree()
    n = len(_redirect_group(tree).find_all('textbox'))
    for uri in listify(uris):
        n += 1
        await page.click(_redirect_group(tree).find('button', 'Add URI'))
        _,group = await _wait_match(page, 'group', 'Authorized redirect URIs',
            pred=lambda g: len(g.find_all('textbox')) == n, timeout=timeout)
        await page.fill_text(group.find_all('textbox')[-1], uri)
        tree = await page.ax_tree()
    return tree


def _created_client(tree):
    "The completion dialog of a created client, with the id and secret it shows"
    dialog = tree.find('dialog', 'OAuth client created')
    values = [n.name.removeprefix('Copy to clipboard: ') for n in dialog.find_all('button', re.compile('Copy to clipboard:'))]
    client_id = next((v for v in values if v.endswith('.apps.googleusercontent.com')), None)
    client_secret = next((v for v in values if v != client_id), None)
    if not client_id or not client_secret: raise RuntimeError('Google did not expose the new client credentials')
    return dialog,dict(client_id=client_id, client_secret=client_secret)


def _read_client(path, project=None, expected_desktop=None):
    data = json.loads(path.read_text())
    desktop = 'installed' in data
    if expected_desktop is not None and desktop != expected_desktop:
        raise ValueError(f'{path} must contain a {"Desktop" if expected_desktop else "Web"} client')
    client = data['installed' if desktop else 'web']
    if project and (saved := client['project_id']) != project:
        raise ValueError(f'{path} belongs to project {saved}, not {project}. Use a separate --output directory.')
    return data,client,desktop


_domain = re.compile('Authorized domain')

def domain_values(tree:AXNode) -> list[str]:
    "Return the authorized-domain values shown on the Branding page."
    return [n.value for n in console_form(tree).find_all('textbox', _domain) if n.value]


class ConsoleProject:
    "A Google Cloud project in a signed-in Console tab. Use `configure_app` or run each consent-screen step separately."
    def __init__(
        self,
        page:Page, # Signed-in Google Cloud Console page
        project_id:str, # Google Cloud project ID to open or create
        timeout:int=10, # Seconds to wait for each Console operation
    ): store_attr()

    async def _open(self, route, role, name=None, **kwargs):
        await self.page.goto(f'https://console.cloud.google.com/{route}?project={self.project_id}', timeout=self.timeout)
        return await wait_ax(self.page, role, name, timeout=self.timeout, **kwargs)

    async def _form_field(self, role, name):
        return (await _wait_match(self.page, role, name, self.timeout, form=True))[1]

    async def _save_form(self, label):
        form = console_form(await self.page.ax_tree())
        await self.page.click(form.find('button', 'Save'), timeout=self.timeout)
        await wait_saved(self.page, self.timeout, label)

    async def ensure_project_ui(
        self,
        name:str|None=None, # Display name when creating; defaults to `project_id`
    ) -> str: # Ensured `project_id`
        "Create `project_id` through the Cloud Console UI unless it already exists."
        if not await self.project_exists_ui(): await self.create_project_ui(name)
        return self.project_id

    async def project_exists_ui(self) -> bool:
        "Return whether the signed-in Console account can open `project_id`."
        label = f'Copy Project ID to clipboard: {self.project_id}'
        tree = await self._open('welcome', 'button', pred=lambda n: n.name in (label, 'Create or select a project'))
        return bool(tree.find('button', label))

    async def create_project_ui(
        self,
        name:str|None=None, # Display name; defaults to `project_id`
    ) -> str: # Created `project_id`
        "Create a Google Cloud project through the Cloud Console UI."
        await self.page.goto(CREATE_URL, timeout=self.timeout)
        await self.page.fill_text(await self._form_field('textbox', 'Project name'), name or self.project_id)
        await self.page.click(await self._form_field('button', 'Edit the project id.'))
        await self.page.fill_text(await self._form_field('textbox', 'Project ID'), self.project_id)
        await self.page.click(await self._form_field('button', 'Create'))
        await wait_ax(self.page, 'button', f'Navigate to {self.project_id} project', timeout=self.timeout)
        return self.project_id

    async def setup_auth(
        self,
        name:str='gclientids', # OAuth application name
        internal:bool=False, # Restrict authorization to the project's organization?
        support_email:str=None, # Require this support/contact email in the signed-in Console session
        accept_terms:bool=True, # Accept Google's API Services terms without pausing?
        terms_timeout:int=600, # Seconds to wait for manual terms acceptance
    ):
        "Initialize the OAuth app's name, audience, and contact details unless it already exists"
        tree = await self._open('auth/overview', 'heading', 'OAuth Overview')
        if not (start := tree.find('link', 'Get started')): return

        await self.page.click(start)
        tree = await wait_ax(self.page, 'heading', re.compile('App Information'), timeout=self.timeout)
        await self.page.fill_text(tree.find('textbox', 'App name'), name)
        _,support = await _wait_match(self.page, 'combobox', 'User support email', self.timeout, pred=lambda n: not n.props.get('disabled'))
        await self.page.click(support)
        email = re.compile(rf'\A{re.escape(support_email)}\Z', re.I) if support_email else re.compile('@')
        _,opt = await _wait_match(self.page, 'option', email, self.timeout)
        await self.page.click(opt)

        async def advance(label, step):
            await self.page.click(await self._form_field('button', 'Next'))
            return console_form(await wait_ax(self.page, 'heading', f'{label}, step {step} of 4, in progress', timeout=self.timeout))

        form = await advance('Audience', 2)
        await self.page.click(form.find('radio', 'Internal' if internal else 'External'))
        form = await advance('Contact Information', 3)
        await self.page.fill_text(form.find('textbox', 'Text field for emails'), opt.name)
        await self.page.press('Enter')
        form = await advance('Finish', 4)
        if accept_terms:
            await self.page.click(form.find('checkbox', re.compile('I agree')))
            await self.page.click(await self._form_field('button', 'Continue'))
            await self.page.click(await self._form_field('button', 'Create'))
        await wait_ax(self.page, 'heading', 'OAuth Overview', timeout=terms_timeout)

    async def set_branding(self) -> bool:
        "Set `gclientid`'s homepage, privacy URL, and authorized domain, returning whether anything changed."
        urls = (('Application home page', HOME_URL), ('Application privacy policy link', PRIVACY_URL))
        tree = await self._open('auth/branding', 'textbox', urls[0][0], within='main')
        changes = [(k,v) for k,v in urls if tree.find('textbox', k, within='main').value != v]
        add_domain = DOMAIN not in domain_values(tree)
        if not changes and not add_domain: return False
        main = self.page.ax('main')
        for label,value in changes: await main.fill('textbox', label, value, timeout=self.timeout)
        if add_domain:
            await main.click('button', 'Add domain', timeout=self.timeout)
            empty = lambda n: not n.value
            await wait_ax(self.page, 'textbox', _domain, within='main', pred=empty, timeout=self.timeout)
            await main.fill('textbox', _domain, DOMAIN, pred=empty, timeout=self.timeout)
        await self._save_form('OAuth branding')
        return True

    async def set_scopes(
        self,
        scopes:list[str]|tuple[str, ...]=MAX.scopes, # Full scope URLs to ensure are declared on the app
    ) -> list[str]: # Newly added scope URLs (empty when all were already declared)
        "Add missing declared scopes without removing existing scopes, returning the newly added scopes."
        missing = [s for s in scopes if s.startswith('https://')]
        if not missing: return []
        tree = await self._open('auth/scopes', 'button', 'Add or remove scopes')
        while True:
            names = {n.name for n in tree.find_all('gridcell', within='main')}
            current = {name.replace(' ', '').replace('.../auth/', AUTH_SCOPE) for name in names}
            missing = _missing(missing, current)
            if not missing: return []
            next_page = tree.find('button', re.compile('Next '), within='main', pred=lambda n: not n.props.get('disabled'))
            if not next_page: break
            await self.page.click(next_page)
            tree = await wait_ax(self.page, 'gridcell', within='main', pred=lambda n: n.name not in names, timeout=self.timeout)
        await self.page.click(tree.find('button', 'Add or remove scopes'))
        title,field = 'Update selected scopes', 'Manually paste scopes'
        await wait_ax(self.page, 'dialog', title, timeout=self.timeout)
        dialog = self.page.ax('dialog', title)
        await dialog.fill('textbox', field, '\n'.join(missing), timeout=self.timeout)
        await dialog.click('button', 'Add to table', timeout=self.timeout)
        await wait_ax(self.page, 'textbox', field, within=('dialog', title), pred=lambda n: not n.value, timeout=self.timeout)
        await dialog.click('button', 'Update', timeout=self.timeout)
        await self.page.wait_for_text(title, present=False, timeout=self.timeout)
        await self._save_form('OAuth scope')
        return missing

    async def publish_app(self) -> None:
        "Publish an External OAuth app unless it is already in production; do not use for Internal apps."
        tree = await self._open('auth/audience', 'heading', 'Audience')
        if tree.find(name='In production'): return
        await self.page.click(tree.find('button', 'Publish app'))
        _,dialog = await _wait_match(self.page, 'alertdialog', 'Push to production?', self.timeout)
        await self.page.click(dialog.find('button', 'Confirm'))
        await wait_ax(self.page, name='In production', timeout=self.timeout)

    @delegates(setup_auth)
    async def configure_app(
        self,
        scopes=MAX.scopes, # Scopes to declare on the Data Access page
        internal:bool=False, # Restrict OAuth authorization to the Cloud project's organization?
        **kwargs
    ):
        "Idempotently configure the project's OAuth app: audience, branding, declared scopes, and publication"
        await self.setup_auth(internal=internal, **kwargs)
        await self.set_branding()
        await self.set_scopes(scopes)
        if not internal: await self.publish_app()

    async def ensure_client(
        self,
        path:str|Path, # Saved client JSON
        name:str='gclientids', # Client name when creating
        desktop:bool=False, # Desktop instead of Web client?
        redirects=None, # Extra Web redirect URIs in addition to `REDIRECT_URIS`
    ) -> Path:
        "Create a missing client or update the saved Web client's redirects. Return the JSON path."
        path = Path(path)
        uris = [*REDIRECT_URIS, *listify(redirects)]
        if not path.exists():
            print(f'Creating the {"Desktop" if desktop else "Web"} OAuth client...')
            await self.create_client(path, name, desktop, uris)
        elif desktop: _read_client(path, self.project_id, expected_desktop=True)
        else:
            print('Updating the Web OAuth client redirect URIs...')
            await self.add_redirects(path, uris)
        return path

    async def create_client(
        self,
        path:str|Path='oauth-client.json', # Destination for Google's client JSON
        name:str='gclientids', # OAuth client name
        desktop:bool=False, # Create a Desktop client instead of a Web client?
        redirects=REDIRECT_URIS, # Authorized redirect URIs of a Web client
    ) -> dict:
        "Create an OAuth client and save its client JSON, in Google's `web` or `installed` shape"
        path = Path(path)
        if path.exists(): raise FileExistsError(path)
        if desktop: app_type,kind,redirects = 'Desktop app','installed',list(DESKTOP_REDIRECT_URIS)
        else: app_type,kind,redirects = 'Web application','web',_missing(redirects)
        tree = await self._open('auth/clients/create', 'heading', 'Create OAuth client ID')
        await self.page.click(tree.find('combobox', 'Application type'))
        _,option = await _wait_match(self.page, 'option', app_type, self.timeout)
        await self.page.click(option)
        tree,field = await _wait_match(self.page, 'textbox', 'Name', self.timeout, form=True)
        await self.page.fill_text(field, name)
        if not desktop: tree = await add_redirect_fields(self.page, redirects, tree, self.timeout)
        await self.page.click(console_form(tree).find('button', 'Create'))
        tree = await wait_ax(self.page, 'term', 'Client secret', timeout=self.timeout)
        dialog,client = _created_client(tree)
        client.update(project_id=self.project_id, auth_uri=AUTH_URI, token_uri=TOKEN_URI, auth_provider_x509_cert_url=CERT_URI, redirect_uris=redirects)
        config = {kind: client}
        _write_json(path, config)
        await self.page.click(dialog.find('button', 'OK'))
        return config

    async def add_redirects(
        self,
        path:str|Path, # Stored Web client JSON
        redirects=REDIRECT_URIS, # Redirect URIs that must be registered
    ) -> list:
        "Register any of `redirects` the Web client lacks, in Google and in its JSON; returns the registered list"
        path = Path(path)
        data,client,_ = _read_client(path, self.project_id, expected_desktop=False)
        tree = await self._open(f'auth/clients/{client["client_id"]}', 'group', 'Authorized redirect URIs')
        current = redirect_values(tree)
        missing = _missing(redirects, current)
        if missing:
            tree = await add_redirect_fields(self.page, missing, tree, self.timeout)
            await self.page.click_and_wait(console_form(tree).find('button', 'Save'), timeout=self.timeout)
            current.extend(missing)
        if client.get('redirect_uris') != current:
            client['redirect_uris'] = current
            _write_json(path, data)
        return current


def _callback_code(payload, state):
    "Validate a copied OAuth callback payload and return its code"
    query = parse_qs(payload.strip().removeprefix('?'), keep_blank_values=True)
    if query.get('state') != [state]: raise RuntimeError('OAuth state did not match')
    codes,errors = query.get('code', []),query.get('error', [])
    if len(codes)+len(errors)!=1 or not (codes or errors)[0]:
        raise RuntimeError('OAuth callback must contain exactly one of code or error')
    if codes: return codes[0]
    detail = query.get('error_description', [''])[0]
    raise RuntimeError(': '.join(filter(None, (errors[0], detail))))


def _is_loopback(uri): return urlparse(uri).hostname in ('127.0.0.1', 'localhost')


def _auth_request(client, scopes, account, redirect_uri, force_consent, desktop=False):
    "Create one PKCE authorization request"
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    state = secrets.token_urlsafe(24)
    if redirect_uri not in client['redirect_uris'] and not (desktop and _is_loopback(redirect_uri)):
        raise ValueError(f'OAuth client does not allow {redirect_uri}')
    params = dict(client_id=client['client_id'], redirect_uri=redirect_uri, response_type='code', scope=' '.join(scopes),
        access_type='offline', include_granted_scopes='true', code_challenge=challenge, code_challenge_method='S256', state=state)
    if force_consent: params['prompt'] = 'consent'
    if account and '@' in account: params['login_hint'] = account
    return 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(params),verifier,state


async def _start_callback(port):
    "Start a one-shot loopback listener; returns the server, its redirect URI, and a future for the callback query string"
    callback = asyncio.get_running_loop().create_future()

    async def receive(reader, writer):
        try:
            request = (await asyncio.wait_for(reader.readline(), 5)).decode()
            target = request.split()[1]
            await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 5)
            query = urlparse(target).query
            if not callback.done(): callback.set_result(query)
            body = b'<h1>Authorization received</h1><p>You can close this tab.</p>'
            status = b'200 OK'
        except Exception as e:
            if not callback.done(): callback.set_exception(e)
            body,status = b'<h1>Invalid OAuth callback</h1>',b'400 Bad Request'
        headers = b'HTTP/1.1 ' + status + b'\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: ' + str(len(body)).encode() + b'\r\nConnection: close\r\n\r\n'
        writer.write(headers + body)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    try: server = await asyncio.start_server(receive, '127.0.0.1', port)
    except OSError as e: raise RuntimeError(f'Local OAuth callback port {port} is busy; retry with --remote') from e
    return server,f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/',callback


async def _oauth_stage(page, labels, timeout):
    "Wait for one OAuth screen or the loopback redirect."
    errors = ['Access blocked:', 'Something went wrong']
    prompts = json.dumps([*labels, *errors])
    expr = f"location.hostname === '127.0.0.1' ? 'redirect' : {prompts}.some(x => document.body?.innerText?.includes(x)) && 'screen'"
    if await wait_google(page, expr, timeout=timeout)=='redirect': return
    tree = await page.ax_tree()
    heading = tree.find('heading', re.compile('|'.join(errors)))
    if heading:
        detail = tree.find(name=re.compile(r'Error 40[03]:'))
        raise RuntimeError(': '.join(x.name for x in (heading, detail) if x))
    return tree


async def _drive_oauth(page, account, timeout):
    "Advance each known Google OAuth screen at most once."
    async def advance(target, labels):
        prev = await page.eval('location.href')
        await page.dom_click(target)
        await wait_google(page, f'location.href !== {json.dumps(prev)}', timeout=timeout)
        return await _oauth_stage(page, labels, timeout)

    consent = ['Select all', 'Continue', 'Allow']
    after_account = ['Advanced', *consent]
    tree = await _oauth_stage(page, ['Choose an account', *after_account], timeout)
    if tree and tree.find('heading', 'Choose an account'):
        accounts = tree.find_all('link', within='main', pred=lambda n: 'Use another account' not in n.name)
        matches = accounts if account is None else [n for n in accounts if account.casefold() in n.name.casefold()]
        if len(matches) != 1: raise ValueError(f'Choose one Google account with account=: {", ".join(n.name for n in accounts)}')
        tree = await advance(matches[0], after_account)
    if tree and (advanced := tree.find('link', 'Advanced') or tree.find('button', 'Advanced')):
        await page.dom_click(advanced)
        _,link = await _wait_match(page, 'link', re.compile('unsafe'), timeout)
        tree = await advance(link, consent)
    if tree and not tree.find('checkbox', 'Select all') and (proceed := tree.find('button', 'Continue')):
        tree = await advance(proceed, consent)
    if tree and (select_all := tree.find('checkbox', 'Select all')):
        await page.dom_click(select_all)
        tree = await page.ax_tree()
    if tree and (confirm := tree.find('button', 'Continue')): tree = await advance(confirm, ['Allow'])
    if tree and (allow := tree.find('button', 'Allow')): await page.dom_click(allow)


async def _dismiss_managed_profile_notice(notice, return_target, timeout):
    "Dismiss Chrome's offer to turn a Workspace web login into a managed browser profile."
    tree = await notice.ax().wait('button', 'Use Chrome without an account', timeout=timeout)
    await notice.dom_click(tree.find('button', 'Use Chrome without an account'))
    await notice.cdp.target.activateTarget(targetId=return_target)


async def _watch_managed_profile_notices(cdp, return_target, timeout):
    "Dismiss managed-profile notices for the duration of a CDP OAuth flow."
    seen = set()
    while True:
        notice = await cdp.wait_for_new_page(seen, url=MANAGED_PROFILE_NOTICE, timeout=timeout)
        seen.add(notice.t)
        await _dismiss_managed_profile_notice(notice, return_target, timeout)


async def _open_cdp(cdp, auth_url, account, timeout):
    "Open an authorization URL in CDP Chrome and wait for its loopback redirect."
    async with await cdp.new_page() as page:
        await cdp.target.activateTarget(targetId=page.t)
        watcher = asyncio.create_task(_watch_managed_profile_notices(cdp, page.t, timeout))

        async def drive():
            await page.goto(auth_url, wait=None)
            await _drive_oauth(page, account, timeout)
            await wait_google(page, "location.hostname === '127.0.0.1'", timeout=timeout)

        flow = asyncio.create_task(drive())
        try:
            done,_ = await asyncio.wait((flow, watcher), return_when=asyncio.FIRST_COMPLETED)
            if watcher in done: await watcher
            await flow
        finally:
            flow.cancel()
            watcher.cancel()
            await asyncio.gather(flow, watcher, return_exceptions=True)


def _verified_email(user, account):
    email = user.get('email')
    if not email: raise RuntimeError('Google did not return an email address')
    if account:
        hint = account.casefold()
        match = hint == email.casefold() if '@' in hint else hint in f'{user.get("name", "")} {email}'.casefold()
        if not match: raise RuntimeError(f'Google authorized {email!r}, not account={account!r}')
    return email


async def _exchange(client, code, verifier, redirect_uri, account):
    async with httpx2.AsyncClient(timeout=10) as http:
        data = dict(client_id=client['client_id'], client_secret=client['client_secret'], code=code,
            code_verifier=verifier, redirect_uri=redirect_uri, grant_type='authorization_code')
        response = await http.post(TOKEN_URI, data=data)
        response.raise_for_status()
        token = response.json()
        userinfo = await http.get('https://openidconnect.googleapis.com/v1/userinfo',
            headers={'Authorization': f'Bearer {token["access_token"]}'})
    userinfo.raise_for_status()
    token['account'] = _verified_email(userinfo.json(), account)
    return token


def _granted_scopes(saved):
    granted = saved.get('scopes') or ()
    return granted.split() if isinstance(granted, str) else granted

def _missing_scopes(saved, scopes): return sorted(set(scopes or ()).difference(_granted_scopes(saved)))

def _matching_refresh(previous, client, scopes, account):
    "Return a matching saved refresh token that covers the requested scopes"
    if previous.get('client_id') != client['client_id']: return
    if not (saved := previous.get('account')): return
    if account and saved.casefold() != account.casefold(): return
    if _missing_scopes(previous, scopes): return
    return previous.get('refresh_token')


async def _reusable_refresh(previous, client, scopes, account):
    "Return a saved refresh token only after Google accepts a refresh grant"
    refresh = _matching_refresh(previous, client, scopes, account)
    if not refresh: return
    data = dict(client_id=client['client_id'], client_secret=client['client_secret'], refresh_token=refresh, grant_type='refresh_token')
    async with httpx2.AsyncClient(timeout=10) as http: response = await http.post(TOKEN_URI, data=data)
    if response.status_code == 400 and response.json().get('error') == 'invalid_grant': return
    response.raise_for_status()
    return refresh


async def authorize_google(
    client_path:str|Path='oauth-client.json', # Web or Desktop client JSON from create_client
    token_path:str|Path='oauth-token.json', # Destination for access and refresh token JSON
    preset:str='google-apps', # Scope preset
    scopes=None, # Additional OAuth scopes
    account:str=None, # Google account email hint and verification
    cdp:CDP=None, # Existing CDP connection; the default browser if omitted
    remote:bool=False, # Use appapis copy/paste instead of a local callback (Web clients only)?
    open_browser:bool=True, # Open the appapis authorization URL in the default browser?
) -> dict:
    "Authorize Google APIs and save refreshable token JSON"
    _,client,desktop = _read_client(Path(client_path))
    token_path = Path(token_path)
    previous = json.loads(token_path.read_text()) if token_path.exists() else {}
    scopes = oauth_config(preset, scopes).scopes
    if remote and desktop: raise ValueError('Desktop clients cannot use the appapis remote redirect; authorize locally')
    account = account or previous.get('account')
    refresh = await _reusable_refresh(previous, client, scopes, account)
    if remote:
        redirect = REMOTE_REDIRECT_URI
        url,verifier,state = _auth_request(client, scopes, account, redirect, not refresh)
        print(f'Open this URL in a browser:\n\n{url}\n')
        if open_browser: webbrowser.open(url)
        payload = input('Paste the result from oauth.appapis.org: ')
    else:
        server,redirect,callback = await _start_callback(0 if desktop else LOCAL_PORT)
        timeout = 600
        async with server, asyncio.timeout(timeout):
            url,verifier,state = _auth_request(client, scopes, account, redirect, not refresh, desktop)
            if cdp: await _open_cdp(cdp, url, account, timeout)
            else: webbrowser.open(url)
            payload = await callback
    token = await _exchange(client, _callback_code(payload, state), verifier, redirect, account)
    token = _authorized_user(token, client, refresh)
    _write_json(token_path, token)
    return token
