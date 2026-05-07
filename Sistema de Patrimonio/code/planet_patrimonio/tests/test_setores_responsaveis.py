import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import app, init_db  # noqa: E402
from models import db, Role, Setor, User  # noqa: E402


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
        for rec in Setor.query.filter(Setor.nome.contains(prefix)).all():
            db.session.delete(rec)
        for rec in User.query.filter(User.username.contains(prefix)).all():
            db.session.delete(rec)
        db.session.commit()


def test_setor_responsavel_rejeita_usuario_inativo_ou_excluido():
    prefix = 'TST-SETOR-RESP'
    with app.app_context():
        init_db()
        _cleanup(prefix)

        role_admin = Role.query.filter_by(name='admin').first()
        assert role_admin is not None

        admin = User(username=f'{prefix}-admin', email=f'{prefix}-admin@teste.com')
        admin.set_password('Adm12345')
        admin.roles.append(role_admin)

        user_ativo = User(username=f'{prefix}-ativo', email=f'{prefix}-ativo@teste.com', ativo=True, excluido=False)
        user_ativo.set_password('123Abc')

        user_inativo = User(username=f'{prefix}-inativo', email=f'{prefix}-inativo@teste.com', ativo=False, excluido=False)
        user_inativo.set_password('123Abc')

        user_excluido = User(username=f'{prefix}-excluido', email=f'{prefix}-excluido@teste.com', ativo=True, excluido=True)
        user_excluido.set_password('123Abc')

        db.session.add_all([admin, user_ativo, user_inativo, user_excluido])
        db.session.commit()

    with app.test_client() as client:
        login = _login(client, f'{prefix}-admin', 'Adm12345')
        assert login.status_code == 302

        page = client.get('/setores', follow_redirects=True)
        assert page.status_code == 200
        html = page.get_data(as_text=True)
        assert f'{prefix}-ativo' in html
        assert f'{prefix}-inativo' not in html
        assert f'{prefix}-excluido' not in html

        with app.app_context():
            user_inativo = User.query.filter_by(username=f'{prefix}-inativo').first()
            assert user_inativo is not None
            inativo_id = user_inativo.id

        with client.session_transaction() as sess:
            token = sess.get('_csrf_token')
        post = client.post(
            '/setores/criar',
            data={
                'csrf_token': token,
                'nome': f'{prefix}-setor-invalido',
                'descricao': 'teste',
                'responsavel_ids': str(inativo_id)
            },
            follow_redirects=True
        )
        assert post.status_code == 200
        assert 'inválidos, excluídos ou desativados' in post.get_data(as_text=True)

        with app.app_context():
            created = Setor.query.filter_by(nome=f'{prefix}-setor-invalido').first()
            assert created is None

    _cleanup(prefix)
