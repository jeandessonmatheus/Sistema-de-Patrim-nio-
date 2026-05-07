import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import app, init_db  # noqa: E402
from models import db, User, Role, Ativo, OrdemServico  # noqa: E402


def _cleanup(prefix):
    with app.app_context():
        for rec in OrdemServico.query.filter(OrdemServico.numero_os.contains(prefix)).all():
            db.session.delete(rec)
        for rec in Ativo.query.filter(Ativo.numero_patrimonio.contains(prefix)).all():
            db.session.delete(rec)
        for rec in User.query.filter(User.username.contains(prefix)).all():
            db.session.delete(rec)
        db.session.commit()


def test_busca_global_route_and_results():
    prefix = 'TST-BG'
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

        ativo = Ativo(numero_patrimonio=f'{prefix}-PAT-001', nome=f'{prefix} Ativo Busca', status='ativo')
        db.session.add(ativo)
        db.session.flush()

        ordem = OrdemServico(
            numero_os=f'{prefix}-OS-001',
            ativo_id=ativo.id,
            descricao_problema=f'{prefix} problema no equipamento',
            prioridade='media',
            status='aberta',
            foto_antes='uploads/teste.jpg',
            usuario_abertura_id=user.id
        )
        db.session.add(ordem)
        db.session.commit()
        user_id = user.id

    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user_id)
            sess['_fresh'] = True

        resp = client.get(f'/busca-global?q={prefix}')
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert 'Busca Global' in body
        assert f'{prefix}-PAT-001' in body
        assert f'{prefix}-OS-001' in body

    _cleanup(prefix)
