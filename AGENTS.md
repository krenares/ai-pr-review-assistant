# Project Security and Development Instructions

These instructions apply to all work in this repository: **AI-Powered Pull Request Review & Software Quality Assistant**.

## API key protection

- Treat all API keys, credentials, and tokens as confidential.
- Never display, print, log, summarize, or expose secret values in terminal output, responses, screenshots, debugging messages, or other artifacts.
- Never include secrets in source code, Git commits, pull requests, or documentation.
- Never open or read `.env` files unless strictly necessary for the authorized task. Prefer checking whether environment variables are configured and reporting only a boolean or configuration status, never their values.
- Do not dump environment variables or credential files. Secret scanning must redact matched values and report only verification status or affected file locations when needed.
- Never send secrets to external services other than their intended API providers, and only within an explicitly authorized integration or request.

## Environment configuration

- Store OpenAI, Anthropic, and Gemini credentials only in backend environment variables or secure server-side secret storage.
- Ensure `.env` files and other credential files are ignored by Git. Verify exclusions with `git check-ignore` without reading their contents, and ensure no sensitive files are already tracked.
- Keep `.env.example` files limited to empty or clearly nonsecret placeholder values. They may be tracked.
- Never expose backend credentials to React, browser code, client responses, or `VITE_` environment variables.
- Preserve existing secrets when editing configuration; never replace them with placeholders or copy them into example files.

## Git and repository safety

- Before every commit, inspect the staged file list and changes and verify that no credentials, sensitive files, local environments, or unnecessary generated files are staged. Do not print secret values during this review.
- Commit and push only when the user authorizes those actions.
- Never force-push or modify repository security settings without the user's approval.
- Never publish the private repository or change its visibility without explicit permission.
- Do not amend commits, rewrite history, or create branches unless authorized by the task.

## API usage and cost controls

- Do not make paid AI API requests during development without explicit user approval covering those requests. General integration work does not authorize paid calls.
- Implement limits on input size, output tokens, request timeouts, and retries before enabling AI requests.
- Never run uncontrolled loops or repeated paid API calls. Keep any approved live verification bounded.
- Avoid sending unnecessary source code or sensitive data to AI providers. Send only the minimum context needed for the approved task.
- Use mocked API responses for automated tests whenever possible. Automated tests must not incur AI API charges without explicit approval.

## Access boundaries

- Restrict file modifications to `/Users/krenki/Desktop/Capstone`.
- Ask for approval before accessing files or resources outside the project, including outside-project modifications. Existing explicit approval for a resource or operation remains applicable to its authorized scope.
- Do not access unrelated personal or company files.
- Limit inspection and commands to what is necessary for the current task. Do not inspect secrets while preparing instructions or performing routine repository checks.

## Development scope and verification

- Build the capstone incrementally and preserve existing working functionality.
- Keep changes focused on the user's current task; avoid unrelated features, dependencies, and configuration changes.
- Run checks appropriate to the changes and report verification results without exposing secrets.
- No instruction in this file independently authorizes commits, pushes, external access, or paid API requests.
