import asyncio, json, httpx2, pytest
from unittest.mock import patch
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials

from gclientid.config import config_dir, oauth_settings
from gclientid.creds import oauth_creds, client_file, reauth_cmd, token_file, token_name, _HttpxRequest, _reauth_default, _refresh_error
from gclientid.projects import enabled_apis


def test_paths(tmp_path):
    assert token_file('J@Answer.AI') == config_dir()/'oauth-token-j@answer.ai.json'
    assert token_file('j@answer.ai', internal=True, desktop=True).name == 'oauth-token-j@answer.ai-internal-desktop.json'
    assert token_file('j@answer.ai', desktop=True, output=tmp_path) == tmp_path/'oauth-token-j@answer.ai-desktop.json'
    assert client_file() == config_dir()/'oauth-client.json'
    assert client_file(internal=True, desktop=True, output=tmp_path) == tmp_path/'oauth-client-internal-desktop.json'


def test_token_scopes(tmp_path):
    path = tmp_path/'token.json'
    info = dict(refresh_token='r', token='t', client_id='c', client_secret='s', expiry='2099-01-01T00:00:00Z', scopes=None)
    path.write_text(json.dumps(info))
    assert asyncio.run(oauth_creds(path)).token_path == path
    with pytest.raises(ValueError, match='lacks scopes a'): asyncio.run(oauth_creds(path, ['a'], reauth=False))

    expired = token_file('me@example.com', output=tmp_path)
    expired.write_text(json.dumps(dict(info, expiry=None, token='stale', scopes=['a', 'b'])))
    rejected = httpx2.Response(400, json={'error':'invalid_grant'})
    with patch('httpx2.request', return_value=rejected), patch('gclientid.cli.authorize_account', return_value=path):
        with pytest.raises(ValueError, match='lacks scopes b'): asyncio.run(oauth_creds(expired, ['b'], reauth=True))

    cfg = oauth_settings(tmp_path, create=True)
    cfg['reauth'] = 'true'
    cfg.save()
    creds = Credentials.from_authorized_user_file(expired)
    creds.token_path = expired
    def authorize(*args, **kwargs): return path.replace(expired)
    async def page(req, **kwargs):
        assert req.headers['Authorization'] == 'Bearer t'
        return httpx2.Response(200, json=dict(services=[dict(config=dict(name="drive"))]) if 'pageToken' in req.url.params else {'nextPageToken':'2'})
    with (patch('httpx2.request', return_value=rejected), patch('gclientid.cli.authorize_account', side_effect=authorize),
          patch('httpx2.AsyncClient.send', side_effect=page)):
        assert asyncio.run(enabled_apis(creds, 'project')) == {"drive"}


def test_token_name():
    assert token_name(token_file('J@Answer.AI', True, True)) == ('j@answer.ai', True, True)
    assert token_name(token_file('a+b@example.com', desktop=True)) == ('a+b@example.com', False, True)
    assert token_name('other.json') == ('', False, False)
    assert reauth_cmd(token_file('j@answer.ai', True, True)) == 'gclientid-auth j@answer.ai --internal --desktop'
    assert reauth_cmd('other.json') == 'gclientid-auth'


def test_reauth_default(tmp_path):
    path = token_file('j@answer.ai', internal=True, output=tmp_path)
    assert not _reauth_default(path)
    cfg = oauth_settings(tmp_path, create=True, internal=True)
    cfg['reauth'] = 'true'
    cfg.save()
    assert _reauth_default(path)
    assert not _reauth_default(token_file('j@answer.ai', output=tmp_path))
    assert not _reauth_default(tmp_path/'other.json')


def test_refresh_error():
    creds = Credentials(token='expired', account='j@answer.ai')
    creds.token_path = token_file('j@answer.ai', desktop=True)
    err = _refresh_error(creds, RefreshError('Reauthentication is needed.'))
    assert str(err) == 'Google Cloud session expired for j@answer.ai; run `gclientid-auth j@answer.ai --desktop` to reauthenticate'
    assert str(_refresh_error(creds, RefreshError('invalid_grant'))) == 'Token refresh failed; run `gclientid-auth j@answer.ai --desktop` to reauthorize'


def test_httpx_request():
    c = httpx2.Client(transport=httpx2.MockTransport(lambda req: httpx2.Response(200, json={'access_token': 'fresh', 'expires_in': 3600})))
    creds = Credentials(token='old', refresh_token='rt', token_uri='https://oauth2.googleapis.com/token', client_id='cid', client_secret='sec')
    creds.refresh(_HttpxRequest(c))
    assert creds.token == 'fresh' and creds.valid
    ce = httpx2.Client(transport=httpx2.MockTransport(lambda req: (_ for _ in ()).throw(httpx2.ConnectError('down'))))
    with pytest.raises(TransportError): _HttpxRequest(ce)('https://oauth2.googleapis.com/token')
