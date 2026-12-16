"""
Optional query parameters: the /ingest contract and the `allowed_params` config.

The ingest tests forward to a real stub HTTP server, so they assert the query
string that actually reaches a destination rather than what requests was given.
"""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from flask import Flask

from helpers import collecting_logger, import_service_module
from router_support import INGRESS_KEY


@pytest.fixture
def destination():
    """A stub internal service that records each request it receives."""
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            length = int(self.headers.get('Content-Length', 0))
            received.append({'path': self.path, 'body': self.rfile.read(length)})
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'{}')

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
    thread.start()
    server.received = received
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def load_routes(tmp_path, monkeypatch):
    """Run the real loader against a routes.yml with the given contents."""
    loader = import_service_module('router', 'config.routes_loader')

    def _load(text):
        routes_file = tmp_path / 'routes.yml'
        routes_file.write_text(text)
        monkeypatch.setattr(loader, 'ROUTES_FILE', routes_file)
        return loader.load_routes()

    return _load


@pytest.fixture
def ingest(destination, load_routes):
    """Post an envelope to a router whose routes point at the stub."""
    base = f'http://127.0.0.1:{destination.server_port}'
    routes = load_routes(f"""
destinations:
  stale:
    method: GET
    url: {base}/api/stale
    allowed_params: [days, project]
  walks.trevor:
    method: GET
    url: {base}/api/walks?user=Trevor
  walks.recent:
    method: GET
    url: {base}/api/walks?user=Trevor
    allowed_params: [limit]
""")
    blueprint = import_service_module('router', 'http_handlers.routes').create_router_blueprint(
        routes, INGRESS_KEY, collecting_logger()
    )
    app = Flask(__name__)
    app.register_blueprint(blueprint)
    client = app.test_client()

    def _ingest(body):
        return client.post('/ingest', headers={'Authorization': f'Bearer {INGRESS_KEY}'}, json=body)

    return _ingest


@pytest.mark.parametrize(
    'name, path',
    [('stale', '/api/stale'), ('walks.trevor', '/api/walks?user=Trevor')],
)
def test_without_params_the_route_url_is_unchanged(ingest, destination, name, path):
    response = ingest({'destination': name, 'payload': {'a': 1}})

    assert response.status_code == 200
    assert destination.received == [{'path': path, 'body': b'{"a": 1}'}]


@pytest.mark.parametrize(
    'params, query',
    [
        ({}, ''),
        ({'days': 10}, '?days=10'),
        ({'days': 1.5}, '?days=1.5'),
        ({'days': True}, '?days=true'),
        ({'days': 10, 'project': 'a b&c=/é'}, '?days=10&project=a+b%26c%3D%2F%C3%A9'),
    ],
    ids=['empty', 'int', 'float', 'bool', 'encoded'],
)
def test_allowed_params_reach_the_destination(ingest, destination, params, query):
    response = ingest({'destination': 'stale', 'params': params, 'payload': {}})

    assert response.status_code == 200
    assert destination.received[0]['path'] == f'/api/stale{query}'


def test_params_are_added_to_a_fixed_query(ingest, destination):
    ingest({'destination': 'walks.recent', 'params': {'limit': 5}, 'payload': {}})

    assert destination.received[0]['path'] == '/api/walks?user=Trevor&limit=5'


@pytest.mark.parametrize(
    'name, params',
    [
        ('stale', {'days': 10, 'limit': 5}),
        ('walks.trevor', {'user': 'Someone'}),
    ],
    ids=['not-in-list', 'route-without-list'],
)
def test_disallowed_param_returns_400(ingest, destination, name, params):
    response = ingest({'destination': name, 'params': params, 'payload': {}})

    assert response.status_code == 400
    assert 'not allowed' in response.get_json()['error']
    assert destination.received == []


@pytest.mark.parametrize(
    'params',
    [None, [], ['days'], 'days=10', 10, {'days': None}, {'days': [1, 2]}, {'days': {'a': 1}}],
    ids=['null', 'empty-list', 'list', 'string', 'number', 'null-value', 'list-value', 'object-value'],
)
def test_wrongly_typed_params_return_400(ingest, destination, params):
    response = ingest({'destination': 'stale', 'params': params, 'payload': {}})

    assert response.status_code == 400
    assert destination.received == []


def test_unknown_destination_is_still_404_with_params(ingest):
    assert ingest({'destination': 'nope', 'params': {'days': 1}, 'payload': {}}).status_code == 404


@pytest.mark.parametrize('line', ['', 'allowed_params:', 'allowed_params: []'], ids=['absent', 'blank', 'empty'])
def test_allowed_params_defaults_to_none_allowed(load_routes, line):
    routes = load_routes(f'destinations:\n  a:\n    url: http://a.test/x?days=14\n    {line}\n')

    assert routes['a']['allowed_params'] == []


@pytest.mark.parametrize(
    'url, allowed',
    [
        ('http://a.test/x', 'days'),
        ('http://a.test/x', '[days, 1]'),
        ('http://a.test/x?days=14', '[days]'),
        ('http://a.test/x?a=1&days=', '[limit, days]'),
    ],
    ids=['not-a-list', 'not-strings', 'default-in-url', 'blank-default-in-url'],
)
def test_loader_rejects_bad_allowed_params(load_routes, url, allowed):
    with pytest.raises(SystemExit):
        load_routes(f'destinations:\n  a:\n    url: {url}\n    allowed_params: {allowed}\n')
