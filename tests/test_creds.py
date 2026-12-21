import asyncio, json, shlex, httpx2, pytest
from unittest.mock import patch
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials

from fastcore.script import anno_parser
from gclientid.cli import authorize_account
from gclientid.config import config_dir, oauth_settings
from gclientid.creds import oauth_creds, client_file, reauth_cmd, saved_tokens, token_file, token_name, _HttpxRequest, refresh_creds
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
    with pytest.raises(ValueError, match='replace other.json'): reauth_cmd('other.json')


def test_recovery(tmp_path):
    path = token_file('j@answer.ai', internal=True, desktop=True, output=tmp_path)
    cfg = oauth_settings(tmp_path, create=True, internal=True)
    cfg['reauth'], cfg['browser'] = 'true', 'cdp-chrome'
    cfg.save()
    cmd = reauth_cmd(path, ['drive', 'mail'])
    args = anno_parser(authorize_account).parse_args(shlex.split(cmd)[1:])
    assert args.account == 'j@answer.ai' and args.Output == tmp_path and args.internal and args.desktop and args.cdp_chrome
    assert args.preset == 'identity' and args.scopes == ['drive', 'mail']
    with pytest.raises(ValueError) as missing: asyncio.run(oauth_creds(path, ['drive', 'mail'], reauth=False))
    assert cmd in str(missing.value)
    creds = Credentials(token='old')
    creds.token_path, creds.required_scopes = tmp_path/'old.json', ['drive', 'mail']
    with patch.object(creds, 'refresh', side_effect=RefreshError('Reauthentication is needed.')):
        with pytest.raises(ValueError, match='session expired') as rejected: asyncio.run(refresh_creds(creds, path, reauth=False))
    assert cmd in str(rejected.value)
    path.write_text(json.dumps(dict(scopes=['drive'])))
    assert reauth_cmd(path, ['mail']) == cmd


def test_httpx_request():
    c = httpx2.Client(transport=httpx2.MockTransport(lambda req: httpx2.Response(200, json={'access_token': 'fresh', 'expires_in': 3600})))
    creds = Credentials(token='old', refresh_token='rt', token_uri='https://oauth2.googleapis.com/token', client_id='cid', client_secret='sec')
    creds.refresh(_HttpxRequest(c))
    assert creds.token == 'fresh' and creds.valid
    ce = httpx2.Client(transport=httpx2.MockTransport(lambda req: (_ for _ in ()).throw(httpx2.ConnectError('down'))))
    with pytest.raises(TransportError): _HttpxRequest(ce)('https://oauth2.googleapis.com/token')


def test_saved_tokens(tmp_path):
    assert saved_tokens(tmp_path/'missing') == []
    p1 = token_file('J@Answer.AI', internal=True, output=tmp_path)
    p1.write_text('{"scopes": ["s1", "s2"]}')
    p2 = token_file('a+b@example.com', desktop=True, output=tmp_path)
    p2.write_text('{bad json')
    (tmp_path/'oauth-token-dir.json').mkdir()
    (tmp_path/'oauth-client.json').write_text('{}')
    res = saved_tokens(tmp_path)
    assert [(t.account, t.internal, t.desktop, t.path, t.scopes) for t in res] == [
        ('a+b@example.com', False, True, p2, []),
        ('j@answer.ai', True, False, p1, ['s1', 's2'])]
