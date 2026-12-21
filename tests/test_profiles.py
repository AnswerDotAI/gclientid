import asyncio, pytest
from gclientid.cli import _Profile, provision
from gclientid.config import project_id


def test_project_id():
    pid = project_id('J@Answer.AI')
    assert pid == project_id('j@answer.ai') and pid.startswith('gclientids-') and len(pid) == 21
    assert project_id('j@answer.ai', internal=True) == pid + '-internal'


def test_profile(tmp_path):
    output = tmp_path/'new'
    def load(scope, **kw):
        return _Profile(output, internal=True, desktop=True, preset=None, scopes=[scope], cdp_chrome=True, remote=False, open_browser=True, **kw)
    profile = load('a')
    assert output.is_dir() and not any(output.iterdir())
    assert profile.cfg.config_file == output/'config-internal.ini'
    assert profile.path == output/'oauth-client-internal-desktop.json'
    assert profile.preset == 'google-apps' and profile.scopes == ['a']
    profile.save(scopes='b c', preset='gmail')
    loaded = load('d')
    assert loaded.preset == 'gmail' and loaded.scopes == ['b', 'c', 'd']
    assert load('d', saved_scopes=False).scopes == ['d']


def test_provision_validates_email_before_setup():
    with pytest.raises(ValueError, match='--authorize'): asyncio.run(provision(authorize='not-an-email', output=__file__))
