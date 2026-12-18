#!/usr/bin/env python3
"""Tests for the Google broker-backed secretary CLI."""

from __future__ import annotations

import base64
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse


MODULE_PATH = Path(__file__).with_name("google-secretary-auth")
loader = importlib.machinery.SourceFileLoader("google_secretary_auth", str(MODULE_PATH))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)


class FakeGoogleHandler(BaseHTTPRequestHandler):
    token_requests: list[dict] = []
    google_requests: list[tuple[str, str | None]] = []
    initial_token = "dummy-access-sentinel"
    refreshed_token = "dummy-refreshed-sentinel"
    unauthorized_once = False
    forbidden = False
    body_data = ""
    body_mime_type = "text/plain"
    message_ids = ["message-1"]

    def log_message(self, format: str, *args: object) -> None:
        return

    def respond(self, status: int, payload: dict) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/oauth/access-token":
            self.token_requests.append(payload)
            token = self.refreshed_token if payload.get("force_refresh") is True else self.initial_token
            self.respond(200, {"access_token": token, "token_type": "Bearer", "expires_at": 1, "scopes": []})
        elif self.path == "/oauth/start":
            self.respond(200, {"authorization_url": "https://accounts.example.test/authorize", "redirect_uri": "https://oauth.example.test/oauth/callback", "scopes": ["calendar.readonly"], "access_token": "must-not-print"})
        else:
            self.respond(404, {"error": "not found"})

    def do_GET(self) -> None:
        if self.path == "/oauth/status":
            self.respond(200, {"authenticated": True, "expires_at": 123, "scopes": ["calendar.readonly"], "access_token": "must-not-print"})
            return

        authorization = self.headers.get("Authorization")
        self.google_requests.append((self.path, authorization))
        if self.unauthorized_once and authorization == f"Bearer {self.initial_token}":
            self.unauthorized_once = False
            self.respond(401, {"error": "unauthorized"})
            return
        if self.forbidden:
            self.respond(403, {"error": "forbidden"})
            return
        if authorization not in {f"Bearer {self.initial_token}", f"Bearer {self.refreshed_token}"}:
            self.respond(401, {"error": "unauthorized"})
            return

        parsed = urlparse(self.path)
        if parsed.path == "/calendar/v3/users/me/calendarList":
            self.respond(200, {"items": [{"id": "primary", "summary": "Work", "description": "private", "timeZone": "UTC"}]})
        elif parsed.path == "/calendar/v3/calendars/primary/events":
            self.respond(200, {"items": [{"id": "event-1", "summary": "Planning", "start": {"dateTime": "2026-09-22T10:00:00Z"}, "end": {"dateTime": "2026-09-22T11:00:00Z"}, "location": "Room 1", "description": "private"}]})
        elif parsed.path == "/gmail/v1/users/me/messages":
            self.respond(200, {"messages": [{"id": message_id, "threadId": "thread-1"} for message_id in self.message_ids]})
        elif parsed.path.startswith("/gmail/v1/users/me/messages/"):
            message_id = parsed.path.rsplit("/", 1)[1]
            if parse_qs(parsed.query).get("format") == ["metadata"]:
                self.respond(200, {"id": message_id, "threadId": "thread-1", "labelIds": ["INBOX"], "snippet": "Preview", "payload": {"headers": [{"name": "Subject", "value": "Agenda"}, {"name": "X-Private", "value": "hidden"}], "body": {"data": "ignored"}}})
            else:
                self.respond(200, {"id": message_id, "threadId": "thread-1", "payload": {"mimeType": self.body_mime_type, "body": {"data": self.body_data}}})
        else:
            self.respond(404, {"error": "not found"})


@contextmanager
def fake_server():
    FakeGoogleHandler.token_requests = []
    FakeGoogleHandler.google_requests = []
    FakeGoogleHandler.initial_token = "dummy-access-sentinel"
    FakeGoogleHandler.refreshed_token = "dummy-refreshed-sentinel"
    FakeGoogleHandler.unauthorized_once = False
    FakeGoogleHandler.forbidden = False
    FakeGoogleHandler.body_data = base64.urlsafe_b64encode(("x" * (16 * 1024 + 8)).encode()).decode().rstrip("=")
    FakeGoogleHandler.body_mime_type = "text/plain"
    FakeGoogleHandler.message_ids = ["message-1"]
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGoogleHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def run_cli(base_url: str, *arguments: str) -> tuple[str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with patch.object(cli, "BROKER_URL", base_url), patch.object(cli, "GOOGLE_API_BASE", base_url):
        with patch.object(sys, "argv", ["google-secretary-auth", *arguments]), patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            cli.main()
    return stdout.getvalue(), stderr.getvalue()


class GoogleSecretaryCliTests(unittest.TestCase):
    def test_default_broker_url_matches_rendered_service_contract(self):
        contract = json.loads((MODULE_PATH.parent / "broker-service-contract.json").read_text(encoding="utf-8"))
        service = contract["service"]
        expected_url = f"http://{service['name']}.{contract['namespace']}.svc.cluster.local:{service['port']}"

        self.assertEqual(contract["chartVersion"], "0.1.0")
        self.assertEqual(service["kind"], "Service")
        self.assertEqual(service["name"], "google-oauth-broker-internal")
        self.assertEqual(service["port"], 8792)
        self.assertEqual(cli.BROKER_URL, expected_url)

    def test_google_reads_use_http_transport_and_keep_existing_limits_and_output(self):
        with fake_server() as base_url:
            output, error = run_cli(base_url, "calendar-list")
            calendars = json.loads(output)["calendars"]
            self.assertEqual(calendars, [{"id": "primary", "summary": "Work", "description": "private", "timeZone": "UTC"}])
            self.assertNotIn("dummy-access-sentinel", output + error)

            output, error = run_cli(base_url, "calendar-events", "--calendar-id", "primary", "--start", "0001-01-01T00:00:00Z", "--end", "9999-12-31T23:59:59Z", "--limit", "20")
            self.assertEqual(json.loads(output)["events"][0]["id"], "event-1")
            self.assertNotIn("dummy-access-sentinel", output + error)

            output, error = run_cli(base_url, "gmail-list", "--query", "from:alice@example.com", "--limit", "20")
            messages = json.loads(output)["messages"]
            self.assertEqual(messages[0]["headers"], [{"name": "Subject", "value": "Agenda"}])
            self.assertNotIn("body", messages[0])
            self.assertNotIn("dummy-access-sentinel", output + error)

            output, error = run_cli(base_url, "gmail-get", "message-1")
            self.assertEqual(len(json.loads(output)["body"]), 16 * 1024)
            self.assertNotIn("dummy-access-sentinel", output + error)

            self.assertEqual(len(FakeGoogleHandler.token_requests), len(FakeGoogleHandler.google_requests))
            self.assertEqual(FakeGoogleHandler.token_requests, [{}] * 5)
            self.assertTrue(all(auth == "Bearer dummy-access-sentinel" for _, auth in FakeGoogleHandler.google_requests))
            self.assertTrue(all(path.startswith(("/calendar/v3/", "/gmail/v1/")) for path, _ in FakeGoogleHandler.google_requests))
            self.assertTrue(all("access-token" not in path for path, _ in FakeGoogleHandler.google_requests))
            event_query = parse_qs(urlparse(FakeGoogleHandler.google_requests[1][0]).query)
            self.assertEqual(event_query["maxResults"], ["20"])
            self.assertEqual(event_query["timeMin"], ["0001-01-01T00:00:00Z"])
            self.assertEqual(event_query["timeMax"], ["9999-12-31T23:59:59Z"])
            gmail_query = parse_qs(urlparse(FakeGoogleHandler.google_requests[2][0]).query)
            self.assertEqual(gmail_query["maxResults"], ["20"])
            self.assertEqual(gmail_query["q"], ["from:alice@example.com"])

    def test_gmail_list_honors_requested_limit_and_html_body_fallback(self):
        with fake_server() as base_url:
            FakeGoogleHandler.message_ids = ["message-1", "message-2"]
            output, _ = run_cli(base_url, "gmail-list", "--limit", "1")
            self.assertEqual([message["id"] for message in json.loads(output)["messages"]], ["message-1"])
            self.assertEqual(len(FakeGoogleHandler.google_requests), 2)
            query = parse_qs(urlparse(FakeGoogleHandler.google_requests[0][0]).query)
            self.assertEqual(query["maxResults"], ["1"])
            self.assertTrue(all("message-2" not in path for path, _ in FakeGoogleHandler.google_requests))

            FakeGoogleHandler.body_mime_type = "text/html"
            FakeGoogleHandler.body_data = base64.urlsafe_b64encode(b"<p>Hello</p><div>World &amp; friends</div>").decode().rstrip("=")
            output, _ = run_cli(base_url, "gmail-get", "message-1")
            self.assertEqual(json.loads(output)["body"], "Hello\nWorld & friends")

    def test_access_token_is_not_written_to_cli_output_logs_or_local_files(self):
        with fake_server() as base_url, tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"HOME": directory, "TMPDIR": directory}):
                output, error = run_cli(base_url, "calendar-list")
            self.assertNotIn("dummy-access-sentinel", output + error)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_status_and_start_filter_token_fields_and_exchange_is_removed(self):
        with fake_server() as base_url:
            output, _ = run_cli(base_url, "status")
            self.assertEqual(json.loads(output), {"authenticated": True, "expires_at": 123, "scopes": ["calendar.readonly"]})
            self.assertNotIn("must-not-print", output)

            output, _ = run_cli(base_url, "start")
            self.assertEqual(set(json.loads(output)), {"authorization_url", "redirect_uri", "scopes"})
            self.assertNotIn("must-not-print", output)

    def test_only_google_401_triggers_one_forced_refresh_and_retry(self):
        with fake_server() as base_url:
            FakeGoogleHandler.initial_token = "dummy-stale-sentinel"
            FakeGoogleHandler.refreshed_token = "dummy-fresh-sentinel"
            FakeGoogleHandler.unauthorized_once = True
            output, error = run_cli(base_url, "calendar-list")

            self.assertEqual(json.loads(output)["calendars"][0]["id"], "primary")
            self.assertEqual(FakeGoogleHandler.token_requests, [{}, {"force_refresh": True}])
            self.assertEqual([auth for _, auth in FakeGoogleHandler.google_requests], ["Bearer dummy-stale-sentinel", "Bearer dummy-fresh-sentinel"])
            self.assertNotIn("dummy-stale-sentinel", output + error)
            self.assertNotIn("dummy-fresh-sentinel", output + error)

    def test_google_non_401_failure_is_not_retried(self):
        with fake_server() as base_url:
            FakeGoogleHandler.forbidden = True
            stdout = io.StringIO()
            stderr = io.StringIO()
            with patch.object(cli, "BROKER_URL", base_url), patch.object(cli, "GOOGLE_API_BASE", base_url):
                with patch.object(sys, "argv", ["google-secretary-auth", "calendar-list"]), patch("sys.stdout", stdout), patch("sys.stderr", stderr):
                    with self.assertRaises(SystemExit) as raised:
                        cli.main()
            self.assertEqual(raised.exception.code, 1)
            self.assertEqual(FakeGoogleHandler.token_requests, [{}])
            self.assertEqual(len(FakeGoogleHandler.google_requests), 1)
            self.assertNotIn("dummy-access-sentinel", stderr.getvalue())

    def test_cli_rejects_limits_and_unsafe_ids_and_has_no_exchange_command(self):
        for arguments in (
            ["calendar-events", "--limit", "21"],
            ["gmail-list", "--limit", "21"],
            ["gmail-get", "../../token.json"],
            ["calendar-events", "--calendar-id", "../primary"],
            ["exchange"],
        ):
            with self.subTest(arguments=arguments), patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit):
                    cli.build_parser().parse_args(arguments)


if __name__ == "__main__":
    unittest.main()
