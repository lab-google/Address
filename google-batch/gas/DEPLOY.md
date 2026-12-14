# Address GAS direct cutover
Staged branch only. No live change until deploy and end-to-end test.
1. Create a separate standalone Apps Script project. Copy Code.gs and appsscript.json. Deploy Web app as owner, access Anyone. No triggers, no Sheets, no data storage.
2. Script Properties: ADDRESS_GITHUB_TOKEN (fine-grained token only lab-google/Address, Actions read/write, metadata read); ADDRESS_CAPTCHA_SECRET (reCAPTCHA v2 for lab-google.github.io); optional ADDRESS_DAILY_LIMIT (default 20, max 100). Never commit either secret. ADDRESS_RATE stores aggregate daily/minute counters only.
3. Put public web app /exec URL and public reCAPTCHA site key into google-batch/config.json. Verify doGet and cross-origin simple POST from GitHub Pages; test invalid/captcha-rejected calls and one public landmark query after controlled cutover. GAS uses a 24-hour signed receipt to restrict artifact retrieval and returns encrypted artifact content only; GitHub Actions preserves encryption and 1-day retention.
4. Merge only after config is ready. Existing old runner workflow and python file removed in this branch; current main remains functional until merge. Old encrypted results branch remains historical; no new result commits. Existing 15-day data update untouched.
5. Do not reuse scheduler's broad GitHub token or change its project. Check GitHub dispatch permission (workflow actor is repo owner), artifact retrieval, pages deploy and original website. If cutover fails, revert commit promptly. No user addresses in tests.

## Existing deployment (2026-12-14)
The standalone script was created and deployed via Scheduler's existing clasp authorization, without modifying its main branch or its live schedule. Script editor: https://script.google.com/home/projects/1AKgm6mfBjjFm8smiAPfxOo1XtqkO4Y3LgfpiuZqa7YWA760ZrdrhcEKL/edit
Web app: https://script.google.com/macros/s/AKfycbwXYP7uVvSj4fOwAaNWyRmxsMJDZjV8WN3KXsfYHu6Ekk7BWd_b6bBEZl6fbz5NoRlpug/exec
Do not create another project. Configure the dedicated token and reCAPTCHA secret in this project's Script Properties, and set the public site key in config.json. No secret belongs in GitHub code or chat. Production main must remain unchanged until real submit and result retrieval are verified.
