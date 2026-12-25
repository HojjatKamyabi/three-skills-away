"""The HTTP client against a small local server."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

from jobmarket.http import Http


@pytest.fixture
def server():
    """Answers /busy with "too many requests" and everything else with XML without a charset."""
    paths = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            body = "<name>Entwickler für Köln – KI</name>".encode()
            self.send_response(429 if self.path == "/busy" else 200)
            self.send_header("Content-Type", "text/xml")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", paths
    httpd.shutdown()
    httpd.server_close()


def test_after_its_retries_the_client_says_which_status_it_got(server):
    url, paths = server
    http = Http(delay_s=0, retries=1)
    http.session.mount("http://", http.session.get_adapter("https://"))  # same retries as online
    with pytest.raises(requests.HTTPError) as error:
        http.get_json(f"{url}/busy")
    assert error.value.response.status_code == 429
    assert paths == ["/busy", "/busy"]  # the first try and one retry


def test_text_without_a_charset_is_read_as_utf8(server):
    url, _ = server  # Personio sends its XML like this
    assert "für Köln – KI" in Http(delay_s=0).get_text(f"{url}/xml")
