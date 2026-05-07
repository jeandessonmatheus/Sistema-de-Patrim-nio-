import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import app, init_db  # noqa: E402


def test_api_health():
    with app.test_client() as client:
        resp = client.get('/api/health')
        assert resp.status_code == 200
        assert resp.json['status'] == 'ok'


def test_api_login_invalid():
    with app.test_client() as client:
        resp = client.post('/api/login', json={'username': 'x', 'password': 'y'})
        assert resp.status_code in [400, 401]
