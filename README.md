# Equity V1-B — read-only paper portfolio dashboard
Deployment candidate; the paper ledger is not activated. No brokerage connection.
Use a NEW separate GitHub repository (preferably private); do not modify the BTC repository.
1. Extract this ZIP. Upload its CONTENTS, including .streamlit/config.toml and .gitignore,
   at the repository root, not the ZIP itself. Do not upload the private GK-T plan, GK-U backup,
   notebooks, databases or credentials.
2. In Streamlit Community Cloud select Create app, deploy an app from GitHub, choose the new
   repository and its main branch, and set Main file path to app.py.
3. In Advanced settings, use the tested Python major/minor indicated by the GK-V summary if offered.
4. In Secrets enter these two TOML keys (replace the placeholders privately):
   APP_PASSWORD = "YOUR_NEW_RANDOM_APP_PASSWORD"
   DATABASE_READ_PASSWORD = "YOUR_EXISTING_GK_U_DASHBOARD_DATABASE_PASSWORD"
   Use a separate app password at least 20 characters long. The database password is the
   same password created in GK-U, NOT the Neon owner password. No URI encoding required.
5. Select Deploy. The site must show only a password prompt before login. After login, verify
   planned capital $100,000, funded capital $0, revision 0 and Awaiting authorization.
   Lock dashboard and confirm its data disappears. Never publish the secret values.
6. Return the app URL and verification result for review. A password-gated public Streamlit app
   is not platform-private; use platform privacy if available. Session throttling is local to
   the session, not a global brute-force defense. Deployment does not authorize activation.
No owner URL, API credential, private launch data, or paper writer is included in this ZIP.
