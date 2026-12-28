import asyncio, pytest
from fastcore.script import anno_parser
from gclientid.cli import provision
from gclientid.creds import _Profile
from gclientid.config import project_id


def test_cli():
    opts = anno_parser(provision).parse_args('-p demo -n test -o apps --scopes a,b --apis a,b --redirects u,v --redirects v'.split())
    assert (opts.Project, opts.Name, str(opts.Output)) == ('demo', 'test', 'apps')
    assert opts.scopes == opts.apis == ['a', 'b'] and opts.redirects == ['u,v', 'v']


def test_project_id():
    pid = project_id('J@Answer.AI')
    assert pid == project_id('j@answer.ai') and pid.startswith('gclientids-') and len(pid) == 21
    assert project_id('j@answer.ai', internal=True) == pid + '-internal'


def test_profile(tmp_path):
    output = tmp_path/'new'
    def load(scope, preset=None, cdp=False, apis=None):
        return _Profile(output, internal=True, desktop=True, preset=preset, scopes=[scope], cdp_chrome=cdp, remote=False, open_browser=True, apis=apis)
    profile = load('a', 'gmail', True, ['one', 'two'])
    assert output.is_dir() and not any(output.iterdir())
    assert profile.cfg.config_file == output/'config-internal.ini'
    assert profile.path == output/'oauth-client-internal-desktop.json'
    assert profile.preset == 'gmail' and profile.extra.scopes == ('a',)
    profile.save('alpha', 'App', None)
    loaded = load('d', 'colab')
    assert loaded.preset == 'colab' and loaded.cdp_chrome and loaded.extra.scopes == ('a', 'd') and loaded.extra.apis == ('one', 'two')
    (output/'oauth-client-internal.json').write_text('{"web":{"project_id":"alpha"}}')
    assert loaded.project('alpha', None) == 'alpha'
    with pytest.raises(ValueError, match='--output'): loaded.project('beta', None)
    loaded.cfg['reauth'] = 'false'
    loaded.save('alpha', 'App', 'me@example.com')
    saved = load('e')
    assert saved.preset == 'gmail' and saved.cfg['reauth'] == 'false'
    loaded.path.write_text('{"installed":{"project_id":"beta"}}')
    with pytest.raises(ValueError, match='--output'): loaded.project(None, None)


def test_provision_validates_email_before_setup():
    with pytest.raises(ValueError, match='--authorize'): asyncio.run(provision(authorize='not-an-email', Output=__file__))
