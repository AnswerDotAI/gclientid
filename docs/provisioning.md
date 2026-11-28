---
title: Cloud projects and OAuth setup
description: Configure Google Cloud projects, APIs, OAuth consent screens, and clients from Python
order: 2
module: gclientid
---

`gclientid` splits provisioning into composable steps: preset and configuration helpers, browser-driven Cloud Console OAuth setup, and REST calls for Resource Manager and Service Usage.

## Presets and configuration

`Preset` pairs OAuth scopes with the Google APIs they require, and `+` unions two presets in order. Built-in presets (`GOOGLE_APPS`, `GMAIL`, `IDENTITY`, `COLAB`, `CLOUD`, `WORKSPACE_ADMIN`, `WORKSPACE_ADDON`, `MAX`) are available in `PRESETS`.

{{< doc Preset >}}

{{< doc oauth_config >}}

{{< doc oauth_settings >}}

{{< doc project_id >}}

{{< doc config_dir >}}

{{< doc output_dir >}}

## Cloud Console OAuth setup

Connect to a signed-in Chrome session with `connect_browser`, then configure the OAuth app, create a Web or Desktop client, register redirect URIs, and run local OAuth authorization with PKCE.

```python
cdp, page = await connect_browser()
await configure_app(page, project_id, internal=True, support_email='me@example.com')
await create_client(page, project_id, 'oauth-client-internal.json')
await add_redirects(page, 'oauth-client-internal.json', ['http://localhost:3000/redirect'])
```

{{< doc connect_browser >}}

{{< doc console_account >}}

{{< doc configure_app >}}

{{< doc create_client >}}

{{< doc add_redirects >}}

{{< doc authorize_google >}}

For finer control than `configure_app`, call the individual consent-screen steps directly.

{{< doc setup_auth >}}

{{< doc set_branding >}}

{{< doc set_scopes >}}

{{< doc publish_app >}}

## Cloud projects and APIs

These REST helpers create, find, and soft-delete Google Cloud projects, grant project IAM roles, and enable Google APIs through Service Usage using an owner's stored Cloud credentials.

```python
await provision_project(
    'me@example.com', project_id, name='gclientids', domain='example.com',
    apis=['cloudresourcemanager.googleapis.com'])
await delete_project('me@example.com', project_id)
```

{{< doc provision_project >}}

{{< doc create_project >}}

{{< doc find_project >}}

{{< doc delete_project >}}

{{< doc enable_apis >}}

{{< doc enabled_apis >}}

{{< doc find_organization >}}

{{< doc grant_project_roles >}}

{{< doc cloud_creds >}}

## Helpers

{{< doc ensure_project_ui >}}

{{< doc create_project_ui >}}

{{< doc project_exists_ui >}}
