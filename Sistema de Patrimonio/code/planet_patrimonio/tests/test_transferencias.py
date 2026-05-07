import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import app, init_db  # noqa: E402
from models import db, User, Role, Setor, Ativo, AtivoTransferencia  # noqa: E402


def _login(client, username, password):
    client.get('/login')
    with client.session_transaction() as sess:
        token = sess.get('_csrf_token')
    return client.post(
        '/login',
        data={'csrf_token': token, 'username': username, 'password': password},
        follow_redirects=False
    )


def _cleanup(prefix):
    with app.app_context():
        for rec in AtivoTransferencia.query.filter(AtivoTransferencia.motivo.contains(prefix)).all():
            db.session.delete(rec)
        for rec in Ativo.query.filter(Ativo.numero_patrimonio.contains(prefix)).all():
            db.session.delete(rec)
        for rec in Setor.query.filter(Setor.nome.contains(prefix)).all():
            db.session.delete(rec)
        db.session.commit()


def test_transferencias_permissoes_e_historico():
    prefix = 'TST-TRF'
    with app.app_context():
        init_db()
        _cleanup(prefix)

        role_usuario = Role.query.filter_by(name='usuario').first()
        role_admin = Role.query.filter_by(name='admin').first()
        assert role_usuario is not None
        assert role_admin is not None

        solicitante = User.query.filter_by(username=f'{prefix}-sol').first()
        if not solicitante:
            solicitante = User(
                username=f'{prefix}-sol',
                email=f'{prefix}-sol@teste.com'
            )
            solicitante.set_password('Sol12345')
            db.session.add(solicitante)
            db.session.flush()
        else:
            solicitante.set_password('Sol12345')
        if role_admin not in solicitante.roles:
            solicitante.roles.append(role_admin)
        solicitante.add_permission('solicitar_transferencia')
        db.session.commit()

        responsavel = User.query.filter_by(username=f'{prefix}-resp').first()
        if not responsavel:
            responsavel = User(
                username=f'{prefix}-resp',
                email=f'{prefix}-resp@teste.com'
            )
            responsavel.set_password('Resp1234')
            db.session.add(responsavel)
            db.session.flush()
        else:
            responsavel.set_password('Resp1234')
        if role_usuario not in responsavel.roles:
            responsavel.roles.append(role_usuario)
        responsavel.add_permission('aprovar_transferencia')
        db.session.commit()

        setor_origem = Setor(nome=f'{prefix}-origem', descricao='origem')
        setor_destino = Setor(nome=f'{prefix}-destino', descricao='destino', responsavel_id=responsavel.id)
        db.session.add(setor_origem)
        db.session.add(setor_destino)
        db.session.commit()

        ativo = Ativo(
            numero_patrimonio=f'{prefix}-PAT-001',
            nome='Ativo teste transferência',
            status='ativo',
            setor_id=setor_origem.id
        )
        db.session.add(ativo)
        db.session.commit()
        ativo_id = ativo.id
        setor_destino_id = setor_destino.id

    # solicitante solicita transferência
    with app.test_client() as client:
        login = _login(client, f'{prefix}-sol', 'Sol12345')
        assert login.status_code == 302
        with client.session_transaction() as sess:
            csrf = sess.get('_csrf_token')
        resp = client.post(
            '/transferencias/solicitar',
            data={
                'csrf_token': csrf,
                'ativo_id': str(ativo_id),
                'setor_destino_id': str(setor_destino_id),
                'assinatura_origem': 'admin',
                'motivo': f'{prefix}-fluxo'
            },
            follow_redirects=False
        )
        assert resp.status_code == 302

    with app.app_context():
        trf = AtivoTransferencia.query.filter_by(ativo_id=ativo_id).order_by(AtivoTransferencia.id.desc()).first()
        assert trf is not None
        assert trf.status == 'solicitada'
        trf_id = trf.id

    # responsável (perfil usuario) não pode solicitar
    with app.test_client() as client:
        login = _login(client, f'{prefix}-resp', 'Resp1234')
        assert login.status_code == 302
        with client.session_transaction() as sess:
            csrf = sess.get('_csrf_token')
        forbidden = client.post(
            '/transferencias/solicitar',
            data={
                'csrf_token': csrf,
                'ativo_id': str(ativo_id),
                'setor_destino_id': str(setor_destino_id),
                'assinatura_origem': 'resp',
                'motivo': f'{prefix}-forbidden'
            },
            follow_redirects=False
        )
        assert forbidden.status_code == 403

    # responsável aprova e histórico deve aparecer
    with app.test_client() as client:
        login = _login(client, f'{prefix}-resp', 'Resp1234')
        assert login.status_code == 302
        with client.session_transaction() as sess:
            csrf = sess.get('_csrf_token')
        approved = client.post(
            f'/transferencias/{trf_id}/aprovar',
            data={'csrf_token': csrf, 'assinatura_destino': 'resp'},
            follow_redirects=False
        )
        assert approved.status_code == 302

        hist = client.get(f'/transferencias?status_hist=aceita&busca_hist={prefix}-PAT-001', follow_redirects=True)
        assert hist.status_code == 200
        text = hist.get_data(as_text=True)
        assert f'{prefix}-PAT-001' in text
        assert 'Aceita' in text

    _cleanup(prefix)
