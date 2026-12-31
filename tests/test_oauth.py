import asyncio, httpx2, pytest
from urllib.parse import parse_qs, urlparse

from gclientid.oauth import (CLOUD, DEV_REDIRECT_URIS, GOOGLE_APPS, LOCAL_REDIRECT_URI, MAX, REMOTE_REDIRECT_URI, _auth_request,
    _callback_code, _local_callback, ConsoleProject, _matching_refresh, _verified_email, oauth_config)


def test_callback_code():
    async def local():
        async with _local_callback(0) as (uri, callback), httpx2.AsyncClient(trust_env=False) as http:
            await http.get(uri+'favicon.ico')
            response = await http.get(uri+'?code=abc%2F123&state=expected')
            assert response.status_code == 200
            return callback.result()
    assert _callback_code(asyncio.run(local()), 'expected') == 'abc/123'
    with pytest.raises(RuntimeError, match='state did not match'): _callback_code('code=abc&state=wrong', 'expected')
    with pytest.raises(RuntimeError, match='access_denied: No thanks'):
        _callback_code('error=access_denied&error_description=No+thanks&state=expected', 'expected')
    with pytest.raises(RuntimeError, match='exactly one'): _callback_code('code=abc&error=access_denied&state=expected', 'expected')
    with pytest.raises(RuntimeError, match='exactly one'): _callback_code('code=a&code=b&state=expected', 'expected')


def test_account():
    user = dict(email='bob@example.com', name='Rob')
    assert _verified_email(user, 'BOB@example.com') == user['email']
    with pytest.raises(RuntimeError, match='not account'): _verified_email(user, 'ob@example.com')


def test_auth_redirect():
    def check(client, uri, desktop=False):
        url,_,_ = _auth_request(client, ['scope'], 'me@example.com', uri, True, desktop)
        assert parse_qs(urlparse(url).query)['redirect_uri'] == [uri]

    web = {'client_id': 'client', 'redirect_uris': [LOCAL_REDIRECT_URI, REMOTE_REDIRECT_URI]}
    for uri in web['redirect_uris']: check(web, uri)
    with pytest.raises(ValueError, match='does not allow'): check(web, 'http://localhost:1/')

    desktop = {'client_id': 'client', 'redirect_uris': ['http://localhost']}
    check(desktop, 'http://127.0.0.1:4321/', desktop=True)
    with pytest.raises(ValueError, match='does not allow'): check(desktop, REMOTE_REDIRECT_URI, desktop=True)


def test_saved_desktop_client(tmp_path):
    path = tmp_path/'oauth-client.json'
    project = ConsoleProject(None, 'demo')
    path.write_text('{"installed":{"project_id":"demo"}}')
    assert asyncio.run(project.ensure_client(path, desktop=True)) == path
    with pytest.raises(ValueError, match='project'): asyncio.run(ConsoleProject(None, 'other').ensure_client(path, desktop=True))
    path.write_text('{"web":{"project_id":"demo"}}')
    with pytest.raises(ValueError, match='Desktop'): asyncio.run(project.ensure_client(path, desktop=True))


def test_presets():
    addon = oauth_config('workspace-addon')
    assert set(CLOUD.scopes) <= set(addon.scopes) and 'gsuiteaddons.googleapis.com' in addon.apis
    assert set(addon.apis) <= set(MAX.apis)
    assert 'https://www.googleapis.com/auth/apps.licensing' in MAX.scopes and 'licensing.googleapis.com' in MAX.apis
    extra = oauth_config('gmail', scopes='https://www.googleapis.com/auth/forms.body', apis='forms.googleapis.com')
    assert extra.scopes[-1].endswith('forms.body') and extra.apis[-1] == 'forms.googleapis.com'
    assert (GOOGLE_APPS + GOOGLE_APPS).scopes == GOOGLE_APPS.scopes
    with pytest.raises(ValueError, match='Unknown preset'): oauth_config('nope')
    assert len(DEV_REDIRECT_URIS) == 8 and all(u.endswith('/redirect') for u in DEV_REDIRECT_URIS)


def test_matching_refresh():
    client = {'client_id': 'client'}
    saved = dict(client_id='client', account='me@example.com', refresh_token='refresh', scopes=['a', 'b'])
    assert _matching_refresh(saved, client, ['a'], 'me@example.com') == 'refresh'
    assert _matching_refresh(saved, client, ['a'], None) == 'refresh'
    assert not _matching_refresh(dict(saved, account=None), client, ['a'], None)
    assert _matching_refresh(dict(saved, scopes='drive gmail'), client, ['gmail'], None) == 'refresh'
    assert not _matching_refresh(saved, client, ['missing'], 'me@example.com')
    assert not _matching_refresh(saved, {'client_id': 'other'}, ['a'], 'me@example.com')
    assert not _matching_refresh(saved, client, ['a'], 'other@example.com')
    assert not _matching_refresh(saved, client, ['a'], 'me')
