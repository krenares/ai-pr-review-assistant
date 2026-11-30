# Local account-feature activation and verification

Migration 0008 is already applied locally. Do not rerun migrations or alter existing
accounts/ownership to test these features. Automated verification uses disposable
accounts/databases and a temporary mail outbox; it never registers real test users.

## GitHub App: remaining owner actions

The application uses **user authorization**, not installation JWT authentication.
No App private key or personal access token is needed for this flow.

1. Open [New GitHub App](https://github.com/settings/apps/new) under your own account.
2. Choose a unique name and homepage `http://127.0.0.1:5173`.
3. Set the authorization **Callback URL** exactly to
   `http://127.0.0.1:5173/api/github/oauth/callback`.
4. Keep **Expire user authorization tokens** selected. Leave **Request user
   authorization during installation** and **Device Flow** unchecked: this app
   starts authorization itself to bind state to your signed-in browser session.
   Leave Setup URL blank; disable Webhook **Active** (no webhook receiver exists).
5. Repository permissions: **Contents: Read-only**, **Pull requests: Read-only**;
   Metadata read is automatic. All other permissions remain No access. Choose
   **Only on this account** for this local setup.
6. Register the App. From its settings copy the **Client ID** (not numeric App ID)
   and generate a client secret. Enter them directly in ignored `backend/.env` as
   `GITHUB_OAUTH_CLIENT_ID` and `GITHUB_OAUTH_CLIENT_SECRET`. Never send them in chat,
   put them in frontend variables, screenshots, logs or Git.
7. The server also needs a securely generated `GITHUB_TOKEN_ENCRYPTION_KEY`. Keep
   this secret stable, backed up privately with database recovery material; losing
   it requires reconnecting GitHub. Never replace an existing valid key. Rotation
   accepts `new,old` keys, with the first used to encrypt new tokens.
8. Keep `GITHUB_OAUTH_SCOPES` empty for a GitHub App. Install the App on **selected
   repositories** only. App authorization and installation are separate: a user
   token can read only repositories accessible to both the user and installation.
9. Restart FastAPI after changing environment configuration, keeping AI provider
   flags and GitHub comment publication disabled. Use **127.0.0.1** consistently;
   switching to localhost changes the session cookie origin.
10. Sign in to PR Review Assistant, open **Account → GitHub → Connect GitHub**,
    re-enter your application password and complete GitHub's consent in the same
    browser within ten minutes. A callback opened without the initiating session
    must fail. Return to Account and use **Show accessible repositories**.
11. Optionally fetch a PR from an explicitly authorized private test repository.
    **Fetching is read-only; do not click Analyze or run a static scan.** A denied
    repository must stay denied. The list shows at most 100 recently updated repos.
12. To disconnect, confirm the application password. The local encrypted connection
    is removed. If GitHub revocation cannot be confirmed, manually revoke the App
    under GitHub Settings → Applications → Authorized GitHub Apps. No automatic
    retry is made for a consumed token renewal.

Organization installations can require owner approval or an active SAML session.
No mocked test proves a particular organization/account permits this App.

Official contracts checked November 30, 2026:
[registration](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app),
[user access and PKCE](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app),
[token renewal](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/refreshing-user-access-tokens),
[grant revocation](https://docs.github.com/en/rest/apps/oauth-applications#delete-an-app-authorization).

The application scrubs OAuth callback query parameters from Uvicorn access logs.
Deployment reverse proxies must independently redact callback queries. HTTPS is
required outside loopback. No OAuth secret or token is returned to React.

## Local email and account walkthrough

`EMAIL_DELIVERY=outbox` is the local default. Messages are owner-only `.eml` files
in ignored `backend/.mail-outbox/`; no SMTP server or external email account is
needed. **Outbox delivery means a file was written, not that a real inbox received
an email.** Open the newest relevant message locally, never paste its bearer link
into logs/chat. Verification/reset tokens are in URL fragments, not query strings.

For any future live account walkthrough, explicitly approve creating a disposable
application account first. Existing accounts and quotas must not be repurposed.

1. Register; read the verification message and click **Confirm email address**.
   Loading the link alone cannot consume it. Before confirmation, login and admin
   approval are blocked. After confirmation, login stays blocked until approval.
2. An administrator approves the account; read the approval notice; sign in.
   Developer permissions/allowances still default to denied/zero.
3. Update the display name. Change password with current-password confirmation;
   other sessions must be signed out and a local notification delivered.
4. Request a password reset from Forgot password. Read the reset message, choose a
   new password and confirm that old sessions and the single-use reset token stop
   working. Reusing an expired/consumed link must not change the password.
5. Request an email change with password confirmation. The old address stays active
   until the new-address link is confirmed. Confirmation signs out all sessions,
   invalidates old reset links, and notifies the old address with the new one masked.
6. Verify session labels, sign out another session, then sign out the current one.
   Browser/device descriptions are coarse user-agent hints, not device identity.
   Older sessions have no historical labels. Only the current session may use its
   current request's browser description, without backfilling stored records.

Approval/rejection succeeds even if notification delivery fails; the administrator
sees the delivery outcome. Registration/reset responses remain generic. With SMTP
instead, configure verified TLS delivery separately; local outbox tests do not
establish SMTP deliverability.

## Private pull request fetch check

After connecting GitHub, open **New Review**, paste the URL of an open pull request
in a private repository the GitHub App is installed on, and select **Fetch Pull
Request**. The title, author, branches and changed files should load through your
connected account. Fetching is read-only: do not select Analyze or run a static scan.
