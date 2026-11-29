"""Configuration paths, settings, and deterministic Google Cloud project IDs for `gclientid`.

Credential and settings files default to `$XDG_CONFIG_HOME/gclientid/` (normally `~/.config/gclientid/`). Separate External (`config.ini`) and Internal (`config-internal.ini`) settings live side by side in the same directory.
"""
# - order: 5
# - title: Configuration and paths

import hashlib
from pathlib import Path

from fastcore.xdg import Config, xdg_config_home

__all__ = ['config_dir', 'output_dir', 'project_id', 'oauth_settings']


def config_dir() -> Path: # Default credential directory `$XDG_CONFIG_HOME/gclientid`
    "Return the default `gclientid` configuration directory."
    return xdg_config_home()/'gclientid'


def output_dir(
    path:Path|str|None=None, # Custom credential directory; uses `config_dir()` when `None`
) -> Path: # Expanded credential directory path
    "Resolve `path` (expanding `~`), falling back to `config_dir()`."
    return config_dir() if path is None else Path(path).expanduser()


def project_id(
    owner:str, # Email of the Google account that owns the project
    internal:bool=False, # Append `-internal` for the separate Internal-audience project?
) -> str: # Deterministic project ID of the form `gclientids-<10 hex>[-internal]`
    """Compute the stable default Google Cloud project ID for `owner`.

    Google requires globally unique project IDs, so `owner` is case-folded and SHA-256 hashed.

    ```{python}
    assert project_id('Me@Example.com') == project_id('me@example.com')
    assert project_id('me@example.com', internal=True).endswith('-internal')
    ```
    """
    return f'gclientids-{hashlib.sha256(owner.casefold().encode()).hexdigest()[:10]}{"-internal" if internal else ""}'


def oauth_settings(
    path:Path|str|None=None, # Credential directory; `config_dir()` when `None`
    create:bool=False, # Create the INI file if it does not exist?
    internal:bool=False, # Load `config-internal.ini` instead of `config.ini`?
) -> Config: # `fastcore.xdg.Config` backed by the selected INI file
    "Load `gclientid` provisioning settings (`config.ini` or `config-internal.ini`)."
    name = 'config-internal.ini' if internal else 'config.ini'
    return Config(output_dir(path), name, create={} if create else None, types=dict(scopes=str.split, apis=str.split))
