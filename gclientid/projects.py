"""Create, inspect, and soft-delete Google Cloud projects, grant IAM roles, and enable APIs.

REST helpers call Resource Manager and Service Usage using an owner's stored `cloud-platform` token (`cloud_creds`), while the Console UI helpers provide the fallback path for bootstrapping a first project without an existing Cloud token.

```python
await provision_project(
    'me@example.com', project_id, name='gclientids', domain='example.com',
    apis=['cloudresourcemanager.googleapis.com'])
await delete_project('me@example.com', project_id)
```

Functions raise `RuntimeError` for Google API errors, missing or ambiguous projects/organizations, or mismatched organization parents, `TimeoutError` when a long-running Resource Manager or Service Usage operation times out, and `ValueError` when the owner's stored Cloud token is missing or invalid.
"""
# - order: 4
# - title: Google Cloud projects and APIs

import asyncio, time

import httpx2
from fastcdp import Page

from .creds import oauth_creds, refresh_creds
from .oauth import CLOUD, _wait_ax
from google.oauth2.credentials import Credentials

__all__ = [
    'provision_project', 'delete_project', 'find_organization', 'create_project', 'find_project',
    'enabled_apis', 'enable_apis', 'grant_project_roles', 'cloud_creds',
    'ensure_project_ui', 'project_exists_ui', 'create_project_ui',
]

PROJECT_ROLES = ('roles/serviceusage.serviceUsageConsumer',)
CREATE_URL = 'https://console.cloud.google.com/projectcreate'
RESOURCE_MANAGER = 'https://cloudresourcemanager.googleapis.com/v3'
SERVICE_USAGE = 'https://serviceusage.googleapis.com/v1'


async def _call(creds, method, url, **kwargs):
    "One authenticated Google API request, returning its JSON; Google's error body is the error message"
    if not creds.valid: await refresh_creds(creds)
    async with httpx2.AsyncClient(timeout=60) as http:
        r = await http.request(method, url, headers={'Authorization': f'Bearer {creds.token}'}, **kwargs)
    if r.is_error: raise RuntimeError(f'{method} {url}: {r.status_code} {r.text}')
    return r.json()


async def _wait_operation(creds, base, operation, timeout=180, poll=1):
    "Wait for a Google long-running operation and return its response"
    deadline = time.monotonic() + timeout
    while not operation.get('done'):
        if time.monotonic() >= deadline: raise TimeoutError(f'Operation did not finish: {operation["name"]}')
        await asyncio.sleep(poll)
        operation = await _call(creds, 'GET', f'{base}/{operation["name"]}')
    if operation.get('error'): raise RuntimeError(operation['error'])
    return operation.get('response')


"""## Project lifecycle and APIs"""


async def provision_project(
    account:str, # Owner Google account email carrying `cloud-platform` access
    project_id:str, # Globally unique Google Cloud project ID to ensure
    name:str|None=None, # Project display name when creating; defaults to `project_id`
    domain:str|None=None, # Workspace domain to place the project under (required for Internal OAuth apps)
    apis:list[str]|tuple[str, ...]=(), # Google API service names to enable
) -> dict: # Resource Manager project dict
    "Idempotently create an optionally organization-owned project, grant Service Usage Consumer access, and enable `apis`."
    creds = await cloud_creds(account)
    parent = (await find_organization(creds, domain))['name'] if domain else None
    project = await find_project(creds, project_id)
    if project and parent and project.get('parent') != parent:
        raise RuntimeError(f'{project_id} belongs to {project.get("parent")}, not {parent}')
    if not project: project = await create_project(creds, project_id, name, parent)
    await grant_project_roles(creds, project['name'], f'user:{account}')
    await enable_apis(creds, project['name'], apis)
    return project


async def delete_project(
    account:str, # Owner Google account email carrying `cloud-platform` access
    project:str, # Project ID or `projects/<id>` resource name to soft-delete
) -> dict|None: # Resource Manager deletion operation response
    "Soft-delete a Cloud project through Resource Manager."
    creds = await cloud_creds(account)
    if not str(project).startswith('projects/'):
        result = await find_project(creds, project)
        if not result: raise RuntimeError(f'Project not found: {project}')
        project = result['name']
    operation = await _call(creds, 'DELETE', f'{RESOURCE_MANAGER}/{project}')
    return await _wait_operation(creds, RESOURCE_MANAGER, operation)


async def find_organization(
    creds:Credentials, # Owner credentials with Resource Manager organization search permissions
    domain:str, # Google Workspace domain (e.g. `'example.com'`)
) -> dict: # Single matching Resource Manager organization dict
    "Find the single visible Google Cloud organization for a Workspace `domain`."
    result = await _call(creds, 'GET', f'{RESOURCE_MANAGER}/organizations:search', params=dict(query=f'domain:{domain}'))
    organizations = result.get('organizations', [])
    if len(organizations) != 1: raise RuntimeError(f'Expected one organization for {domain}, found {len(organizations)}')
    return organizations[0]


async def create_project(
    creds:Credentials, # Owner credentials with Resource Manager create permissions
    project_id:str, # Globally unique Google Cloud project ID
    name:str|None=None, # Display name; defaults to `project_id`
    parent:str|None=None, # Optional parent resource name (e.g. `'organizations/123'`)
) -> dict: # Created Resource Manager project dict
    "Create a Google Cloud project through Resource Manager and wait for the operation to finish."
    body = dict(projectId=project_id, displayName=name or project_id)
    if parent: body['parent'] = parent
    operation = await _call(creds, 'POST', f'{RESOURCE_MANAGER}/projects', json=body)
    return await _wait_operation(creds, RESOURCE_MANAGER, operation)


async def find_project(
    creds:Credentials, # Owner credentials with Resource Manager read permissions
    project_id:str, # Globally unique Google Cloud project ID to search for
) -> dict|None: # Resource Manager project dict, or `None` if not found
    "Find an accessible Cloud project by its globally unique `project_id`."
    result = await _call(creds, 'GET', f'{RESOURCE_MANAGER}/projects:search', params=dict(query=f'id:{project_id}'))
    matches = [p for p in result.get('projects', []) if p.get('projectId') == project_id]
    if len(matches) > 1: raise RuntimeError(f'Found multiple projects named {project_id}')
    return matches[0] if matches else None


def _proj_name(project): return project if str(project).startswith('projects/') else f'projects/{project}'


async def enabled_apis(
    creds:Credentials, # Owner credentials with Service Usage read permissions
    project:str, # Project ID or `projects/<id>` resource name
) -> set[str]: # Enabled Google API service names
    "Return the set of Google API service names currently enabled on `project`."
    project = _proj_name(project)
    enabled,params = set(),dict(filter='state:ENABLED', pageSize=200)
    while True:
        result = await _call(creds, 'GET', f'{SERVICE_USAGE}/{project}/services', params=params)
        enabled.update(s['config']['name'] for s in result.get('services', []))
        if not (token := result.get('nextPageToken')): return enabled
        params['pageToken'] = token


async def enable_apis(
    creds:Credentials, # Owner credentials with Service Usage permissions
    project:str, # Project ID or `projects/<id>` resource name
    apis:list[str]|tuple[str, ...], # Google API service names to enable (e.g. `'gmail.googleapis.com'`)
) -> list[str]: # Newly enabled service names (empty when all were already enabled)
    "Enable only missing Google APIs through Service Usage in batches of 20, returning the newly enabled names."
    project = _proj_name(project)
    enabled = await enabled_apis(creds, project)
    apis = [a for a in dict.fromkeys(apis) if a not in enabled]
    for i in range(0, len(apis), 20):
        operation = await _call(creds, 'POST', f'{SERVICE_USAGE}/{project}/services:batchEnable', json=dict(serviceIds=apis[i:i+20]))
        await _wait_operation(creds, SERVICE_USAGE, operation)
    return apis


def _add_roles(policy, member, roles):
    "Add one member to roles in an IAM policy without duplicating bindings"
    bindings = policy.setdefault('bindings', [])
    for role in roles:
        binding = next((b for b in bindings if b.get('role') == role), None)
        if binding is None:
            binding = dict(role=role, members=[])
            bindings.append(binding)
        if member not in binding['members']: binding['members'].append(member)
    return policy


async def grant_project_roles(
    creds:Credentials, # Owner credentials with IAM policy permissions on `project`
    project:str, # Project ID or `projects/<id>` resource name
    member:str, # IAM principal (e.g. `'user:me@example.com'`)
    roles:tuple[str, ...]|list[str]=PROJECT_ROLES, # IAM roles to ensure `member` holds
) -> dict: # Current or updated project IAM policy dict
    "Idempotently grant project IAM `roles` to `member`."
    project = _proj_name(project)
    policy = await _call(creds, 'POST', f'{RESOURCE_MANAGER}/{project}:getIamPolicy', json={})
    if all(any(b.get('role') == role and member in b.get('members', []) for b in policy.get('bindings', [])) for role in roles): return policy
    _add_roles(policy, member, roles)
    return await _call(creds, 'POST', f'{RESOURCE_MANAGER}/{project}:setIamPolicy', json=dict(policy=policy))


async def cloud_creds(
    account:str, # Google account email whose stored token holds `cloud-platform` scope
) -> Credentials: # Valid `google.oauth2.credentials.Credentials` carrying `CLOUD.scopes`
    "Load the owner's stored token, requiring Google Cloud (`cloud-platform`) access."
    return await oauth_creds(account=account, scopes=CLOUD.scopes)


"""## Console UI fallback

Browser-driven Console helpers used by `gclientid` when provisioning a first project without an existing `cloud-platform` token.
"""


async def ensure_project_ui(
    page:Page, # Signed-in Google Cloud Console page
    project_id:str, # Google Cloud project ID to ensure
    name:str|None=None, # Display name when creating; defaults to `project_id`
    timeout:int=30, # Seconds to wait for each Console step
) -> str: # Ensured `project_id`
    "Create `project_id` through the Cloud Console UI unless it already exists."
    if not await project_exists_ui(page, project_id, timeout): await create_project_ui(page, project_id, name, timeout)
    return project_id


async def project_exists_ui(
    page:Page, # Signed-in Google Cloud Console page
    project_id:str, # Google Cloud project ID to check
    timeout:int=10, # Seconds to wait for the Console header to load
) -> bool: # `True` when the signed-in account can open `project_id`
    "Return whether the signed-in Console account can open `project_id`."
    await page.goto(f'https://console.cloud.google.com/welcome?project={project_id}', timeout=timeout)
    label = f'Copy Project ID to clipboard: {project_id}'
    tree = await _wait_ax(page, 'button', pred=lambda n: n.name in (label, 'Create or select a project'), timeout=timeout)
    return bool(tree.find('button', label))


async def create_project_ui(
    page:Page, # Signed-in Google Cloud Console page
    project_id:str, # Desired globally unique Google Cloud project ID
    name:str|None=None, # Display name; defaults to `project_id`
    timeout:int=30, # Seconds to wait for each Console step
) -> str: # Created `project_id`
    "Create a Google Cloud project through the Cloud Console UI."
    await page.goto(CREATE_URL, timeout=timeout)
    tree = await _wait_ax(page, 'textbox', 'Project name', timeout=timeout)
    form = tree.find('main').find('form')
    await page.fill_text(form.find_id('textbox', 'Project name'), name or project_id)
    tree = await _wait_ax(page, 'button', 'Edit the project id.', timeout=timeout)
    await page.click(tree.find('main').find('form').find_id('button', 'Edit the project id.'))
    tree = await _wait_ax(page, 'textbox', 'Project ID', timeout=timeout)
    await page.fill_text(tree.find('main').find('form').find_id('textbox', 'Project ID'), project_id)
    tree = await _wait_ax(page, 'button', 'Create', timeout=timeout)
    await page.click(tree.find('main').find('form').find_id('button', 'Create'))
    await _wait_ax(page, 'button', f'Navigate to {project_id} project', timeout=timeout)
    return project_id


