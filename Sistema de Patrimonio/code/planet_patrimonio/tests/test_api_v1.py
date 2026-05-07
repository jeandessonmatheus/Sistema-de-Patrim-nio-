import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import app, init_db  # noqa: E402
from models import db, User, Role, Ativo, OrdemServico, ApiRefreshToken, RateLimitBucket  # noqa: E402


def _cleanup(prefix):
    with app.app_context():
        for rec in ApiRefreshToken.query.all():
            db.session.delete(rec)
        for rec in OrdemServico.query.filter(OrdemServico.numero_os.contains(prefix)).all():
            db.session.delete(rec)
        for rec in Ativo.query.filter(Ativo.numero_patrimonio.contains(prefix)).all():
            db.session.delete(rec)
        for rec in User.query.filter(User.username.contains(prefix)).all():
            db.session.delete(rec)
        db.session.commit()


def test_api_v1_health():
    with app.test_client() as client:
        resp = client.get('/api/v1/health')
        assert resp.status_code == 200
        data = resp.get_json()
        assert data['status'] == 'ok'
        assert data['version'] == 'v1'


def test_api_v1_pagination_ativos():
    prefix = 'TST-V1'
    username = f'{prefix}-admin'
    password = 'Adm12345'
    with app.app_context():
        init_db()
        _cleanup(prefix)
        role_admin = Role.query.filter_by(name='admin').first()
        assert role_admin is not None

        user = User(username=username, email=f'{username}@teste.com')
        user.set_password(password)
        user.roles.append(role_admin)
        db.session.add(user)
        db.session.flush()

        for i in range(3):
            db.session.add(Ativo(
                numero_patrimonio=f'{prefix}-PAT-{i}',
                nome=f'Ativo {i}',
                status='ativo'
            ))
        db.session.commit()

    with app.test_client() as client:
        login = client.post('/api/v1/login', json={'username': username, 'password': password})
        assert login.status_code == 200
        token = login.get_json()['token']
        resp = client.get('/api/v1/ativos?page=1&per_page=2', headers={'Authorization': f'Bearer {token}'})
        assert resp.status_code == 200
        data = resp.get_json()
        assert 'items' in data
        assert 'pagination' in data
        assert data['pagination']['page'] == 1
        assert data['pagination']['per_page'] == 2
        assert data['pagination']['total'] >= 3
        assert len(data['items']) <= 2

    _cleanup(prefix)


def test_api_v1_session_token_with_web_session():
    prefix = 'TST-V1-SESS'
    username = f'{prefix}-admin'
    password = 'Adm12345'
    with app.app_context():
        init_db()
        _cleanup(prefix)
        role_admin = Role.query.filter_by(name='admin').first()
        assert role_admin is not None

        user = User(username=username, email=f'{username}@teste.com')
        user.set_password(password)
        user.roles.append(role_admin)
        db.session.add(user)
        db.session.commit()

    with app.test_client() as client:
        login = client.post('/api/v1/login', json={'username': username, 'password': password})
        assert login.status_code == 200
        token = login.get_json()['token']

        resp = client.post('/api/v1/session-token', headers={'Authorization': f'Bearer {token}'})
        assert resp.status_code == 200
        data = resp.get_json()
        assert data['token']
        assert data['refresh_token']

        alertas = client.get('/api/v1/alertas', headers={'Authorization': f"Bearer {data['token']}"})
        assert alertas.status_code == 200

    _cleanup(prefix)


def test_api_v1_detail_endpoints():
    prefix = 'TST-V1-DET'
    username = f'{prefix}-admin'
    password = 'Adm12345'
    ativo_id = None
    os_id = None
    with app.app_context():
        init_db()
        _cleanup(prefix)
        role_admin = Role.query.filter_by(name='admin').first()
        assert role_admin is not None

        user = User(username=username, email=f'{username}@teste.com')
        user.set_password(password)
        user.roles.append(role_admin)
        db.session.add(user)
        db.session.flush()

        ativo = Ativo(
            numero_patrimonio=f'{prefix}-PAT-001',
            nome='Ativo detalhe',
            status='ativo'
        )
        db.session.add(ativo)
        db.session.flush()
        ativo_id = ativo.id

        ordem = OrdemServico(
            numero_os=f'{prefix}-OS-001',
            ativo_id=ativo.id,
            descricao_problema='Teste endpoint detalhe',
            prioridade='alta',
            status='aberta',
            foto_antes='uploads/teste.jpg',
            usuario_abertura_id=user.id
        )
        db.session.add(ordem)
        db.session.flush()
        os_id = ordem.id
        db.session.commit()

    with app.test_client() as client:
        login = client.post('/api/v1/login', json={'username': username, 'password': password})
        assert login.status_code == 200
        token = login.get_json()['token']
        headers = {'Authorization': f'Bearer {token}'}

        ativo_resp = client.get(f'/api/v1/ativos/{ativo_id}', headers=headers)
        assert ativo_resp.status_code == 200
        ativo_data = ativo_resp.get_json()
        assert ativo_data['id'] == ativo_id
        assert ativo_data['numero_patrimonio'] == f'{prefix}-PAT-001'
        assert 'historico' in ativo_data

        os_resp = client.get(f'/api/v1/ordens-servico/{os_id}', headers=headers)
        assert os_resp.status_code == 200
        os_data = os_resp.get_json()
        assert os_data['id'] == os_id
        assert os_data['numero_os'] == f'{prefix}-OS-001'
        assert 'checklist' in os_data
        assert 'anexos' in os_data

    _cleanup(prefix)


def test_healthz_endpoint():
    with app.test_client() as client:
        resp = client.get('/healthz')
        assert resp.status_code == 200
        payload = resp.get_json()
        assert payload['status'] == 'ok'
        assert payload['db_ok'] is True


def test_api_v1_ops_health():
    prefix = 'TST-V1-OPS'
    username = f'{prefix}-admin'
    password = 'Adm12345'
    with app.app_context():
        init_db()
        _cleanup(prefix)
        role_admin = Role.query.filter_by(name='admin').first()
        assert role_admin is not None
        user = User(username=username, email=f'{username}@teste.com')
        user.set_password(password)
        user.roles.append(role_admin)
        db.session.add(user)
        db.session.commit()

    with app.test_client() as client:
        login = client.post('/api/v1/login', json={'username': username, 'password': password})
        assert login.status_code == 200
        token = login.get_json()['token']
        resp = client.get('/api/v1/ops/health', headers={'Authorization': f'Bearer {token}'})
        assert resp.status_code == 200
        data = resp.get_json()
        assert data['status'] == 'ok'
        assert 'backlog_os' in data
        assert 'transferencias_pendentes' in data

    _cleanup(prefix)


def test_api_login_rate_limit():
    with app.app_context():
        RateLimitBucket.query.filter(
            RateLimitBucket.scope.in_(['web_login', 'api_blueprint', 'api_login'])
        ).delete(synchronize_session=False)
        db.session.commit()
    with app.test_client() as client:
        blocked = None
        for _ in range(25):
            blocked = client.post('/api/v1/login', json={})
            if blocked.status_code == 429:
                break
        assert blocked is not None
        assert blocked.status_code == 429
