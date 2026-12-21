import asyncio, json, httpx2, pytest
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials

from gclientid.config import config_dir, oauth_settings
from gclientid.creds import oauth_creds, client_file, reauth_cmd, saved_tokens, token_file, token_name, _HttpxRequest, _reauth_default, _refresh_error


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
