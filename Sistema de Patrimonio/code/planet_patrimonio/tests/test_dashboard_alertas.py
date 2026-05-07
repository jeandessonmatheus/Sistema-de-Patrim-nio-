import os
import sys
from datetime import timedelta

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import app, init_db, utcnow  # noqa: E402
from models import db, User, Role, Setor, Ativo, OrdemServico, AtivoTransferencia  # noqa: E402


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
        for rec in OrdemServico.query.filter(OrdemServico.numero_os.contains(prefix)).all():
            db.session.delete(rec)
        for rec in Ativo.query.filter(Ativo.numero_patrimonio.contains(prefix)).all():
            db.session.delete(rec)
        for rec in Setor.query.filter(Setor.nome.contains(prefix)).all():
            db.session.delete(rec)
        for rec in User.query.filter(User.username.contains(prefix)).all():
            db.session.delete(rec)
        db.session.commit()


def test_dashboard_alertas_operacionais_renderiza():
    prefix = 'TST-ALERTA'
    with app.app_context():
        init_db()
        _cleanup(prefix)

        role_admin = Role.query.filter_by(name='admin').first()
        assert role_admin is not None

        user = User.query.filter_by(username=f'{prefix}-admin').first()
        if not user:
            user = User(
                username=f'{prefix}-admin',
                email=f'{prefix}-admin@teste.com'
            )
            user.set_password('Adm12345')
            db.session.add(user)
            db.session.flush()
        else:
            user.set_password('Adm12345')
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
            nome='Ativo alerta dashboard',
            status='ativo',
            setor_id=setor_origem.id
        )
        db.session.add(ativo)
        db.session.flush()

        os_item = OrdemServico(
            numero_os=f'{prefix}-OS-001',
            ativo_id=ativo.id,
            descricao_problema='Teste de alerta urgente',
            prioridade='urgente',
            status='aberta',
            foto_antes='uploads/teste.jpg',
            usuario_abertura_id=user.id
        )
        db.session.add(os_item)

        transferencia = AtivoTransferencia(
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
        db.session.add(transferencia)
        db.session.commit()

    with app.test_client() as client:
        login = _login(client, f'{prefix}-admin', 'Adm12345')
        assert login.status_code == 302
        dash = client.get('/dashboard', follow_redirects=True)
        assert dash.status_code == 200
        html = dash.get_data(as_text=True)
        assert 'Alertas Operacionais' in html
        assert 'OS urgentes pendentes' in html
        assert 'Transferências sem confirmação' in html
        assert 'TAXA OS ATRASADAS' in html
        assert 'PENDÊNCIAS CRÍTICAS' in html
        assert 'SLA COMPLIANCE' not in html
        assert 'Backlog por Setor' not in html
        assert 'ATIVOS SEM INVENTÁRIO' not in html

    _cleanup(prefix)
