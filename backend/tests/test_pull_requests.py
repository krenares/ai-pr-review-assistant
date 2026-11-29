import copy
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from pydantic import ValidationError

from github_service import (
    GitHubError, GitHubService, MAX_PATCH_CHARACTERS,
    MAX_TOTAL_PATCH_CHARACTERS, Settings,
)
from main import app
from schemas import FetchPullRequestRequest, parse_pull_request_url
from auth_support import sign_in

URL = "https://github.com/example/project/pull/42"
METADATA = {
    "number": 42, "title": "Fix a bug", "body": "Description",
    "user": {"login": "developer"}, "state": "open",
    "head": {"ref": "fix"}, "base": {"ref": "main", "repo": {"private": False}},
    "changed_files": 1, "additions": 2, "deletions": 1,
}


def changed_file(number=1, patch_text="@@ -1 +1 @@\n-old\n+new"):
    return {"filename": f"file{number}.py", "status": "modified",
            "additions": 2, "deletions": 1, "patch": patch_text}


class URLTests(unittest.TestCase):
    def test_valid_urls(self):
        for url in [URL, URL + "/", "https://github.com/my-org/repo.name-1/pull/123"]:
            with self.subTest(url=url):
                self.assertEqual(FetchPullRequestRequest(url=url).url, url)
        self.assertEqual(parse_pull_request_url(URL), ("example", "project", 42))

    def test_invalid_urls(self):
        for url in [
            "http://github.com/example/project/pull/42",
            "https://github.com.evil.test/example/project/pull/42",
            "https://evil.test/example/project/pull/42",
            "https://api.github.com/example/project/pull/42",
            "https://user:secret@github.com/example/project/pull/42",
            "https://github.com:443/example/project/pull/42",
            "https://github.com/example/project/issues/42",
            "https://github.com/example/project/pull/0",
            "https://github.com/example/project/pull/-1",
            "https://github.com/example/project/pull/abc",
            URL + "/files", URL + "?diff=split", URL + "#files",
            "https://github.com/example/../pull/42",
            "https://github.com/example/%2e%2e/pull/42",
            "https://github.com/example/project%2fother/pull/42",
            "\n" + URL, URL + "\t", "https://[bad", "",
        ]:
            with self.subTest(url=url), self.assertRaises(ValidationError):
                FetchPullRequestRequest(url=url)

    def test_missing_or_non_string_url(self):
        for body in [{}, {"url": None}, {"url": 42}]:
            with self.subTest(body=body), self.assertRaises(ValidationError):
                FetchPullRequestRequest.model_validate(body)


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    def service(self, handler, token=None):
        return GitHubService(Settings(token=token), httpx.MockTransport(handler))

    def handler(self, metadata=None, files=None):
        def respond(request):
            return httpx.Response(200, json=(files if files is not None else [changed_file()])
                                  if request.url.path.endswith("/files") else (metadata or METADATA))
        return respond

    async def test_response_mapping_and_fixed_host_without_auth(self):
        requests = []
        def respond(request):
            requests.append(request)
            return self.handler()(request)
        result = await self.service(respond).fetch(URL)
        self.assertEqual(result.repository, "example/project")
        self.assertEqual((result.number, result.title, result.description, result.author),
                         (42, "Fix a bug", "Description", "developer"))
        self.assertEqual((result.state, result.source_branch, result.target_branch), ("open", "fix", "main"))
        self.assertEqual((result.changed_files, result.additions, result.deletions), (1, 2, 1))
        self.assertEqual(result.files[0].patch_status, "available")
        self.assertEqual(result.files[0].filename, "file1.py")
        self.assertFalse(result.incomplete)
        self.assertTrue(all(r.url.host == "api.github.com" and r.url.scheme == "https" for r in requests))
        self.assertTrue(all("Authorization" not in r.headers for r in requests))
        self.assertEqual(requests[0].extensions["timeout"]["read"], 10)

    async def test_token_is_only_sent_upstream(self):
        def respond(request):
            self.assertEqual(request.headers["Authorization"], "Bearer test-token")
            return self.handler()(request)
        service = self.service(respond, token="test-token")
        result = await service.fetch(URL)
        self.assertNotIn("test-token", result.model_dump_json())
        self.assertNotIn("test-token", repr(service.settings))

    async def test_deleted_author_and_empty_description(self):
        meta = dict(METADATA, user=None, body=None)
        result = await self.service(self.handler(metadata=meta)).fetch(URL)
        self.assertEqual(result.author, "[deleted]")
        self.assertIsNone(result.description)

    async def test_private_repository_rejected_before_files(self):
        meta = copy.deepcopy(METADATA)
        meta["base"]["repo"]["private"] = True
        with self.assertRaises(GitHubError) as error:
            await self.service(self.handler(metadata=meta)).fetch(URL)
        self.assertEqual(error.exception.status_code, 403)

    async def test_pagination(self):
        pages = []
        def respond(request):
            if not request.url.path.endswith("/files"):
                return httpx.Response(200, json=dict(METADATA, changed_files=101))
            self.assertEqual(request.url.params["per_page"], "100")
            page = int(request.url.params["page"])
            pages.append(page)
            return httpx.Response(200, json=[changed_file(i) for i in range(100)] if page == 1 else [changed_file(100)])
        result = await self.service(respond).fetch(URL)
        self.assertEqual(pages, [1, 2])
        self.assertEqual(len(result.files), 101)
        self.assertFalse(result.incomplete)

    async def test_file_limit_and_omitted_count(self):
        pages = []
        def respond(request):
            if not request.url.path.endswith("/files"):
                return httpx.Response(200, json=dict(METADATA, changed_files=250))
            page = int(request.url.params["page"])
            pages.append(page)
            return httpx.Response(200, json=[changed_file(i) for i in range((page - 1) * 100, page * 100)])
        result = await self.service(respond).fetch(URL)
        self.assertEqual(pages, [1, 2])
        self.assertEqual(len(result.files), 200)
        self.assertEqual(result.files_omitted, 50)
        self.assertTrue(result.incomplete)

    async def test_patch_limits(self):
        files = [changed_file(i, "a" * (MAX_PATCH_CHARACTERS + 1)) for i in range(12)]
        result = await self.service(self.handler(dict(METADATA, changed_files=12), files)).fetch(URL)
        self.assertEqual(len(result.files[0].patch), MAX_PATCH_CHARACTERS)
        self.assertEqual(result.files[0].patch_status, "truncated")
        self.assertEqual(result.files[-1].patch_status, "omitted")
        self.assertEqual(sum(len(f.patch or "") for f in result.files), MAX_TOTAL_PATCH_CHARACTERS)
        self.assertTrue(result.incomplete)

    async def test_missing_patches_and_early_empty_page(self):
        result = await self.service(self.handler(dict(METADATA, changed_files=2), [changed_file(patch_text=None)])).fetch(URL)
        self.assertEqual(result.files[0].patch_status, "unavailable")
        self.assertEqual(result.files_omitted, 1)
        self.assertTrue(result.incomplete)

    async def test_partial_failure_preserves_metadata(self):
        def respond(request):
            if request.url.path.endswith("/files"):
                return httpx.Response(503)
            return httpx.Response(200, json=METADATA)
        result = await self.service(respond).fetch(URL)
        self.assertEqual(result.title, "Fix a bug")
        self.assertEqual(result.files_omitted, 1)
        self.assertIn("File retrieval stopped", result.warnings[0])

    async def test_http_errors_and_no_redirects(self):
        for status, headers, expected in [
            (404, {}, 404), (401, {}, 502), (403, {}, 403),
            (403, {"x-ratelimit-remaining": "0"}, 429),
            (403, {"retry-after": "10"}, 429), (429, {}, 429),
            (500, {}, 502), (301, {"location": "https://evil.test"}, 502),
        ]:
            calls = []
            def respond(request):
                calls.append(request)
                return httpx.Response(status, headers=headers, text="private upstream detail test-token")
            with self.subTest(status=status, headers=headers), self.assertRaises(GitHubError) as error:
                await self.service(respond).fetch(URL)
            self.assertEqual(error.exception.status_code, expected)
            self.assertNotIn("test-token", error.exception.message)
            self.assertEqual(len(calls), 1)

    async def test_rate_limit_message_without_headers(self):
        with self.assertRaises(GitHubError) as error:
            await self.service(lambda r: httpx.Response(403, text="secondary rate limit")).fetch(URL)
        self.assertEqual(error.exception.status_code, 429)

    async def test_timeout_and_network_failure(self):
        for exception, expected in [(httpx.ReadTimeout, 504), (httpx.ConnectError, 502)]:
            def respond(request):
                raise exception("sensitive internal information", request=request)
            with self.subTest(exception=exception), self.assertRaises(GitHubError) as error:
                await self.service(respond).fetch(URL)
            self.assertEqual(error.exception.status_code, expected)
            self.assertNotIn("sensitive", error.exception.message)

    async def test_malformed_metadata(self):
        for response in [httpx.Response(200, text="not JSON"), httpx.Response(200, json={})]:
            with self.subTest(response=response), self.assertRaises(GitHubError) as error:
                await self.service(lambda r: response).fetch(URL)
            self.assertEqual(error.exception.status_code, 502)

    async def test_malformed_file_data_is_incomplete(self):
        result = await self.service(self.handler(files=[{"filename": "bad.py"}])).fetch(URL)
        self.assertTrue(result.incomplete)
        self.assertEqual(result.files_omitted, 1)


class EndpointTests(unittest.TestCase):
    def setUp(self):
        sign_in(self, app)
        self.client = TestClient(app)

    def test_health_unchanged(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_invalid_url_does_not_call_github(self):
        with patch("main.GitHubService.fetch", new_callable=AsyncMock) as fetch:
            response = self.client.post("/api/pull-requests/fetch", json={"url": "https://evil.test/pr/1"})
            self.assertEqual(response.status_code, 422)
            fetch.assert_not_awaited()

    def test_error_status_mapping(self):
        with patch("main.GitHubService.fetch", new_callable=AsyncMock, side_effect=GitHubError(404, "Public pull request not found.")):
            response = self.client.post("/api/pull-requests/fetch", json={"url": URL})
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["detail"], "Public pull request not found.")

    def test_success_contract(self):
        # Obtain an actual validated response using the same mocked service mapping.
        import asyncio
        result = asyncio.run(GitHubService(Settings(), httpx.MockTransport(
            lambda r: httpx.Response(200, json=[changed_file()] if r.url.path.endswith('/files') else METADATA)
        )).fetch(URL))
        with patch("main.GitHubService.fetch", new_callable=AsyncMock, return_value=result):
            response = self.client.post("/api/pull-requests/fetch", json={"url": URL})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), result.model_dump())

    def test_cors_post_preflight(self):
        for origin in ["http://localhost:5173", "http://127.0.0.1:5173"]:
            response = self.client.options("/api/pull-requests/fetch", headers={
                "Origin": origin, "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["access-control-allow-origin"], origin)
        response = self.client.options("/api/pull-requests/fetch", headers={
            "Origin": "https://evil.test", "Access-Control-Request-Method": "POST",
        })
        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_invalid_timeout_configuration(self):
        for value in ["0", "-1", "31", "nan", "invalid"]:
            with self.subTest(value=value), patch.dict(os.environ, {"GITHUB_REQUEST_TIMEOUT_SECONDS": value}):
                response = self.client.post("/api/pull-requests/fetch", json={"url": URL})
                self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
