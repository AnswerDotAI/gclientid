r"""Create personal Google Cloud projects and OAuth clients, navigate Google Cloud Console, and load or authorize refreshable Google API tokens.

### Browser and human handoff

- setup: public Python API in a persistent kernel, not user-run CLIs; browser control: `doc(fastcdp.skill)`
- connection: `connect_browser()` (normal Chrome, `chrome://inspect/#remote-debugging`, 60s approval); `connect_browser(default_browser=False)` (CDP Chrome on port 9223 via `fastcdp-setup`, separate profile); reuse open sessions; open and navigate `https://console.cloud.google.com/` directly
- human pauses: sign-in, passkey/verification prompts, unresolved account or use-case choices only; sole signed-in account auto-selected unless conflicting with request or saved setup; saved settings and defaults over flag questionnaires; ToS acceptance automatic by default

### Workflow and modules

- end-to-end (`gclientid`): `provision` and `authorize_account` converge safely on reruns
- Console automation (`gclientid.oauth`): `console_account(page)` for bootstrap; `ConsoleProject(page, project_id, timeout=10)` methods (`configure_app` or `setup_auth`/`set_branding`/`set_scopes`/`publish_app`, `ensure_client` (create or update; returns path), `create_client`, `add_redirects`), general Console helpers (`wait_ax`, `wait_google`, `wait_saved`, `console_form`, `signin_challenge`, `wait_signin`), open-form helpers (`add_redirect_fields`, `redirect_values`, `domain_values`), and presets (`oauth_config`; provisioning declares and enables `max` once so later authorizations pick subsets without revisiting Console)
- projects and APIs (`gclientid.projects`): REST lifecycle (`provision_project`, `enable_apis`, `delete_project`, etc. via `cloud_creds` owner `cloud-platform` token); `ConsoleProject` UI methods (`ensure_project_ui`, `project_exists_ui`, `create_project_ui`)
- token store and config (`gclientid.creds`, `gclientid.config`): `$XDG_CONFIG_HOME/gclientid/`, private permissions (`0600`/`0640`); `oauth_creds`, `refresh_creds`, `reauthorize`, `logout`, path/settings helpers

### Gotchas

- secrets: `create_client` and `authorize_google` return dicts containing secrets; assign results, never display
- remote clients: `create_client` checks local JSON only, not Console; missing local file != missing remote client; inspect Console's client list before recreating
- project presence: `No project selected` flashes while projects load; check via `project_exists_ui` (`Copy Project ID to clipboard` vs `Create or select a project`); inaccessible projects look absent
- Angular timing: routes render after `load`; wait via `wait_ax` and `wait_saved` for in-place saves (`add_redirects` navigates on Save via `click_and_wait`); `wait_ax` and `wait_google` pause up to 600s on sign-in/passkey redirects
- audience: External apps publish `In production` (unverified, 100 lifetime users; Testing expires Gmail grants in 7 days); Internal apps require a Workspace org (`owner` + `internal=True`), store `-internal` files alongside External, and skip `publish_app`
"""
