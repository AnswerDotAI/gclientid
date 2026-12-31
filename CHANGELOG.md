<!-- do not remove -->

## 0.1.21

### Bug Fixes

- Keep local OAuth authorization open for the redirect after a favicon request ([#35](https://github.com/AnswerDotAI/gclientid/pull/35)), thanks to [@jph00](https://github.com/jph00)


## 0.1.20

### New Features

- Configure OAuth clients through ConsoleProject and verify the signed-in owner ([#34](https://github.com/AnswerDotAI/gclientid/pull/34)), thanks to [@jph00](https://github.com/jph00)


## 0.1.19

### Bug Fixes

- Wait for the requested account and form controls during Google OAuth setup ([#33](https://github.com/AnswerDotAI/gclientid/pull/33)), thanks to [@jph00](https://github.com/jph00)


## 0.1.18

### Breaking Changes

- Separate account grants from setup defaults and simplify CLI options ([#32](https://github.com/AnswerDotAI/gclientid/pull/32)), thanks to [@jph00](https://github.com/jph00)


## 0.1.17

### Bug Fixes

- Avoid opening an unused browser tab during authorization ([#31](https://github.com/AnswerDotAI/gclientid/pull/31)), thanks to [@jph00](https://github.com/jph00)


## 0.1.16

### Bug Fixes

- Require a saved account before reusing a refresh token ([#30](https://github.com/AnswerDotAI/gclientid/pull/30)), thanks to [@jph00](https://github.com/jph00)


## 0.1.15

### Bug Fixes

- Prevent provisioning with OAuth clients from another Google Cloud project ([#29](https://github.com/AnswerDotAI/gclientid/pull/29)), thanks to [@jph00](https://github.com/jph00)


## 0.1.14

### Bug Fixes

- Preserve requested scopes and token directories during reauthorization ([#28](https://github.com/AnswerDotAI/gclientid/pull/28)), thanks to [@jph00](https://github.com/jph00)


## 0.1.13

### Bug Fixes

- Preserve required OAuth scopes and use replacement credentials after reauthorization ([#27](https://github.com/AnswerDotAI/gclientid/pull/27)), thanks to [@jph00](https://github.com/jph00)


## 0.1.12

### New Features

- Authorize a Google account with --authorize EMAIL ([#26](https://github.com/AnswerDotAI/gclientid/pull/26)), thanks to [@jph00](https://github.com/jph00)


## 0.1.11

### Bug Fixes

- Validate authorization callbacks and retain scopes ([#25](https://github.com/AnswerDotAI/gclientid/pull/25)), thanks to [@jph00](https://github.com/jph00)


## 0.1.10

### New Features

- Use fastcore `atomic_save` and `mkdir_private` for private credential files and directories ([#23](https://github.com/AnswerDotAI/gclientid/issues/23))


## 0.1.9

### New Features

- Add gclientid.skill, promote Console helpers, adopt fastcdp 0.0.34, and migrate docs to fastship ([#22](https://github.com/AnswerDotAI/gclientid/pull/22)), thanks to [@jph00](https://github.com/jph00)


## 0.1.8

### Bugs Squashed

- Accept bare project IDs in enabled_apis, enable_apis, and grant_project_roles ([#21](https://github.com/AnswerDotAI/gclientid/pull/21)), thanks to [@jph00](https://github.com/jph00)


## 0.1.7

### New Features

- Add colab preset to OAuth presets and max, wait for URL changes on OAuth transitions, and handle intermediate Continue screen ([#20](https://github.com/AnswerDotAI/gclientid/issues/20))
- Batch-enable APIs via Service Usage with owner Cloud token, add sign-in challenge waits, and make Console steps convergent and public ([#17](https://github.com/AnswerDotAI/gclientid/issues/17))


## 0.1.6

### New Features

- Register port 8080 callbacks for web OAuth clients ([#16](https://github.com/AnswerDotAI/gclientid/pull/16)), thanks to [@jph00](https://github.com/jph00)


## 0.1.5

### New Features

- Add Desktop OAuth client, converging idempotent provisioning with stable per-owner project IDs, and token loading with auto re-authorization ([#14](https://github.com/AnswerDotAI/gclientid/issues/14))


## 0.1.4

### New Features

- Add Enterprise License Manager scope and API to workspace-admin and max presets; auto-dismiss Chrome managed-profile notice during OAuth ([#12](https://github.com/AnswerDotAI/gclientid/issues/12))


## 0.1.3

### New Features

- Add bootstrap provisioning and flexible Google authorization ([#10](https://github.com/AnswerDotAI/gclientid/pull/10)), thanks to [@jph00](https://github.com/jph00)
- Add maximum-access OAuth and minimize reauthentication ([#9](https://github.com/AnswerDotAI/gclientid/pull/9)), thanks to [@jph00](https://github.com/jph00)

### Bugs Squashed

- Validate credential output before Google-side actions ([#11](https://github.com/AnswerDotAI/gclientid/pull/11)), thanks to [@jph00](https://github.com/jph00)


## 0.1.2

### New Features

- Add broad Google OAuth presets and separate account authorization ([#8](https://github.com/AnswerDotAI/gclientid/pull/8)), thanks to [@jph00](https://github.com/jph00)


## 0.1.1

### New Features

- Add an end-to-end CLI for Gmail OAuth setup ([#7](https://github.com/AnswerDotAI/gclientid/pull/7)), thanks to [@jph00](https://github.com/jph00)


## 0.1.0

### New Features

- Require fastcdp 0.0.8 ([#6](https://github.com/AnswerDotAI/gclientid/pull/6)), thanks to [@jph00](https://github.com/jph00)
- Use normal Chrome by default ([#5](https://github.com/AnswerDotAI/gclientid/pull/5)), thanks to [@jph00](https://github.com/jph00)
- Create local Gmail OAuth credential files ([#4](https://github.com/AnswerDotAI/gclientid/pull/4)), thanks to [@jph00](https://github.com/jph00)
- Document personal Gmail OAuth setup ([#3](https://github.com/AnswerDotAI/gclientid/pull/3)), thanks to [@jph00](https://github.com/jph00)
- Publish the privacy policy with GitHub Pages ([#2](https://github.com/AnswerDotAI/gclientid/pull/2)), thanks to [@jph00](https://github.com/jph00)
- Add Google Cloud project lifecycle automation ([#1](https://github.com/AnswerDotAI/gclientid/pull/1)), thanks to [@jph00](https://github.com/jph00)
