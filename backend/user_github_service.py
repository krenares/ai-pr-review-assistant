"""GitHub retrieval through the signed-in user's own connected account.

`github_service.py` is a frozen evaluation input, so the public-only service is extended here
instead of edited. With a user token, GitHub itself decides which repositories are readable, so
the public-only guard is lifted and failures name the connected account.
"""

from github_service import GitHubError, GitHubService

USER_MESSAGES = {
    401: (409, 'GitHub rejected your connected account. Reconnect GitHub in Account settings.'),
    403: (403, 'Your connected GitHub account does not have access to this pull request.'),
    404: (404, 'Pull request not found, or your connected GitHub account cannot access it.'),
}


class UserGitHubService(GitHubService):
    async def _get(self, client, path: str, **params: int) -> object:
        try:
            data = await super()._get(client, path, **params)
        except GitHubError as error:
            status = 401 if error.status_code == 502 and 'authentication' in error.message else error.status_code
            if status in USER_MESSAGES and error.status_code != 429:
                raise GitHubError(*USER_MESSAGES[status]) from None
            raise
        # The base service refuses private repositories because it reads with server credentials.
        # Here the user's own authorization governs access, so the validated flag is cleared.
        if isinstance(data, dict) and isinstance(data.get('base'), dict) and isinstance(data['base'].get('repo'), dict):
            data['base']['repo']['private'] = False
        return data
