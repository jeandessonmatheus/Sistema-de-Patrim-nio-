import os
import sys
from datetime import timedelta

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import app, init_db, utcnow  # noqa: E402
from models import db, User, Role, Setor, Ativo, OrdemServico, AtivoTransferencia, ApiRefreshToken  # noqa: E402


def _cleanup(prefix):
    with app.app_context():
        for rec in ApiRefreshToken.query.all():
            db.session.delete(rec)
        for rec in AtivoTransferencia.query.filter(AtivoTransferencia.motivo.contains(prefix)).all():
            db.session.delete(rec)
        for rec in OrdemServico.query.filter(OrdemServico.numero_os.contains(prefix)).all():
            db.session.delete(rec)
        for rec in Ativo.query.filter(Ativo.numero_patrimonio.contains(prefix)).all():
            db.session.delete(rec)
        for rec in Setor.query.filter(Setor.nome.contains(prefix)).all():
            db.session.delete(rec)
        for rec in User.query.filter(User.username.contains(prefix)).all():
            db.session.delete(rec)
        db.session.commit()


def test_api_refresh_logout_and_alertas():
    prefix = 'TST-API2'
    username = f'{prefix}-user'
    password = 'Api12345'
    with app.app_context():
        init_db()
        _cleanup(prefix)

        role_admin = Role.query.filter_by(name='admin').first()
        assert role_admin is not None

        user = User.query.filter_by(username=username).first()
        if not user:
            user = User(username=username, email=f'{username}@teste.com')
            user.set_password(password)
            user.roles.append(role_admin)
            db.session.add(user)
            db.session.flush()
        else:
            user.set_password(password)
            if role_admin not in user.roles:
                user.roles.append(role_admin)
        db.session.commit()

        setor_origem = Setor(nome=f'{prefix}-origem', descricao='origem')
        setor_destino = Setor(nome=f'{prefix}-destino', descricao='destino', responsavel_id=user.id)
        setor_destino.responsaveis = [user]
        db.session.add(setor_origem)
        db.session.add(setor_destino)
        db.session.commit()

        ativo = Ativo(
            numero_patrimonio=f'{prefix}-PAT-001',
            nome='Ativo API alertas',
            status='ativo',
            setor_id=setor_origem.id
        )
        db.session.add(ativo)
        db.session.flush()

        os_item = OrdemServico(
            numero_os=f'{prefix}-OS-001',
            ativo_id=ativo.id,
            descricao_problema='Teste API alertas',
            prioridade='urgente',
            status='aberta',
            foto_antes='uploads/teste.jpg',
            usuario_abertura_id=user.id
        )
        db.session.add(os_item)

        trf = AtivoTransferencia(
            ativo_id=ativo.id,
            setor_origem_id=setor_origem.id,
            setor_destino_id=setor_destino.id,
            assinatura_origem='origem',
            assinatura_destino='PENDENTE',
            motivo=f'{prefix}-pendente',
            usuario_id=user.id,
            status='solicitada',
            created_at=utcnow() - timedelta(hours=30)
        )
        db.session.add(trf)
        db.session.commit()

    with app.test_client() as client:
        login_resp = client.post('/api/login', json={'username': username, 'password': password})
        assert login_resp.status_code == 200
        body = login_resp.get_json()
        assert body.get('token')
        assert body.get('refresh_token')

        access_token = body['token']
        refresh_token = body['refresh_token']

        alertas_resp = client.get(
            '/api/alertas',
            headers={'Authorization': f'Bearer {access_token}'}
        )
        assert alertas_resp.status_code == 200
        alertas_json = alertas_resp.get_json()
        assert 'resumo' in alertas_json
        assert 'os_urgentes' in alertas_json
        assert 'transferencias_sem_confirmacao' in alertas_json

        refresh_resp = client.post('/api/refresh', json={'refresh_token': refresh_token})
        assert refresh_resp.status_code == 200
        refreshed = refresh_resp.get_json()
        assert refreshed.get('token')
        assert refreshed.get('refresh_token')
        assert refreshed['refresh_token'] != refresh_token

        logout_resp = client.post('/api/logout', json={'refresh_token': refreshed['refresh_token']})
        assert logout_resp.status_code == 200

        refresh_after_logout = client.post('/api/refresh', json={'refresh_token': refreshed['refresh_token']})
        assert refresh_after_logout.status_code == 401

    _cleanup(prefix)
