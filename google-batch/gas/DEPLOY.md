# Address GAS direct cutover

Use the existing standalone [Address Direct Query project](https://script.google.com/home/projects/1AKgm6mfBjjFm8smiAPfxOo1XtqkO4Y3LgfpiuZqa7YWA760ZrdrhcEKL/edit). Push `Code.gs` and `appsscript.json` and update the existing deployment with clasp. The Web App executes as the deployer and permits anonymous access. Run `doGet` as the deployer in the editor if Google requires first-time consent for external HTTP requests. Anyone can check `/exec` without triggering a run.

Configure these Script Properties in the standalone project:

- `ADDRESS_GITHUB_TOKEN` — fine-grained token issued by the repository owner, scoped to `lab-google/Address` with Actions read/write and GitHub's required Metadata read.
- `ADDRESS_CAPTCHA_SECRET` — optional reCAPTCHA v2 checkbox secret for `lab-google.github.io`. When using reCAPTCHA, put the matching public site key in `google-batch/config.json`. The default configuration uses a short-lived signed proof of work bound to the encrypted submission, with replay protection and minute/day submission limits.
- `ADDRESS_PREVIEW=true` — dispatch to `address-gas-direct` before cutover. Remove this property to dispatch to `main`.
- `ADDRESS_DAILY_LIMIT` — optional daily submission limit. Defaults to 20 and is capped at 100. `ADDRESS_RATE` holds aggregate counters.

From the checkout run `python google-batch/test_live_page.py --preview`. It serves only the staged static assets at the production origin in its isolated browser and uses the live abuse check, GAS, GitHub Actions and Artifact endpoints. It checks one desktop query and a mobile-emulated two-address query, including Run ID, progress, reload, decryption and CSV. Check job timestamps, encrypted Artifact contents and retention with GitHub CLI.

After preview acceptance, deploy from `main` through `pages.yml`, which builds the original site from the published dataset and adds the batch page to the same release. Switch GAS to `main`, verify both production URLs, and confirm the legacy command workflow and Address-only Supabase integration are retired. Keep the nationwide data update schedule and central GAS scheduler in service.
