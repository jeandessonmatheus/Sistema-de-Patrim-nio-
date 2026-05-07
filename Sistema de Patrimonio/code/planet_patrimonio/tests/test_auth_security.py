import os
import re
import sys
from urllib.parse import urlparse

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

import app as app_module  # noqa: E402
from app import app, init_db  # noqa: E402
from models import db, User, LoginAttemptState, RateLimitBucket  # noqa: E402


def _cleanup(prefix):
    with app.app_context():
        LoginAttemptState.query.filter(LoginAttemptState.attempt_key.contains(prefix.lower())).delete(synchronize_session=False)
        RateLimitBucket.query.filter(RateLimitBucket.bucket_key.contains(prefix)).delete(synchronize_session=False)
        User.query.filter(User.username.contains(prefix)).delete(synchronize_session=False)
        db.session.commit()


def _csrf_from_page(client, path):
    client.get(path)
    with client.session_transaction() as sess:
        return sess.get('_csrf_token')


def test_password_recovery_flow_with_email(monkeypatch):
    prefix = 'TST-REC'
    username = f'{prefix}-user'
    email = f'{username}@teste.com'
    old_password = 'Old12345'
    new_password = 'Nova12345'
    sent = {}

    def fake_send_email(to_email, subject, text_body, html_body=None):
        sent['to'] = to_email
        sent['subject'] = subject
        sent['text'] = text_body
        sent['html'] = html_body
        return True

    monkeypatch.setattr(app_module, 'send_email_smtp', fake_send_email)

    with app.app_context():
        init_db()
        _cleanup(prefix)
        user = User(username=username, email=email)
        user.set_password(old_password)
        db.session.add(user)
        db.session.commit()

    with app.test_client() as client:
        csrf = _csrf_from_page(client, '/esqueceu-senha')
        resp = client.post(
            '/esqueceu-senha',
            data={'csrf_token': csrf, 'email': email},
            follow_redirects=False
        )
        assert resp.status_code == 302
        assert sent.get('to') == email

        match = re.search(r'https?://\S+/recuperar-senha/\S+', sent.get('text', ''))
        assert match is not None
        recovery_url = match.group(0)
        recovery_path = urlparse(recovery_url).path

        get_reset = client.get(recovery_path)
        assert get_reset.status_code == 200
        csrf = _csrf_from_page(client, recovery_path)
        post_reset = client.post(
            recovery_path,
            data={
                'csrf_token': csrf,
                'password': new_password,
                'confirm_password': new_password
            },
            follow_redirects=False
        )
        assert post_reset.status_code == 302

    with app.app_context():
        user = User.query.filter_by(username=username).first()
        assert user is not None
        assert user.check_password(new_password)

    _cleanup(prefix)


def test_login_lock_is_persistent_across_sessions():
    prefix = 'TST-LOCK'
    username = f'{prefix}-user'
    password = 'Seg12345'

    with app.app_context():
        init_db()
        _cleanup(prefix)
        user = User(username=username, email=f'{username}@teste.com')
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

    with app.test_client() as client:
        csrf = _csrf_from_page(client, '/login')
        for _ in range(app_module.LOGIN_ATTEMPT_MAX_TRIES):
            client.post(
                '/login',
                data={'csrf_token': csrf, 'username': username, 'password': 'senha_errada'},
                follow_redirects=True
            )

    with app.test_client() as client2:
        csrf = _csrf_from_page(client2, '/login')
        locked = client2.post(
            '/login',
            data={'csrf_token': csrf, 'username': username, 'password': password},
            follow_redirects=True
        )
        assert locked.status_code == 200
        assert 'Muitas tentativas inv' in locked.get_data(as_text=True)

    _cleanup(prefix)


def test_web_rate_limit_for_password_recovery(monkeypatch):
    prefix = 'TST-RATE'
    email = f'{prefix.lower()}@teste.com'
    monkeypatch.setenv('WEB_PASSWORD_RECOVERY_RATE_LIMIT', '2')
    monkeypatch.setenv('WEB_PASSWORD_RECOVERY_RATE_WINDOW_SECONDS', '120')

    with app.app_context():
        RateLimitBucket.query.filter_by(scope='web_password_recovery').delete(synchronize_session=False)
        db.session.commit()

    with app.test_client() as client:
        csrf = _csrf_from_page(client, '/esqueceu-senha')
        first = client.post('/esqueceu-senha', data={'csrf_token': csrf, 'email': email}, follow_redirects=False)
        second = client.post('/esqueceu-senha', data={'csrf_token': csrf, 'email': email}, follow_redirects=False)
        third = client.post('/esqueceu-senha', data={'csrf_token': csrf, 'email': email}, follow_redirects=False)
        assert first.status_code == 302
        assert second.status_code == 302
        assert third.status_code == 429


def test_initial_admin_password_policy_rejects_weak_passwords():
    errors = app_module.validate_initial_admin_credentials('admin', 'admin123')
    assert errors

    strong_errors = app_module.validate_initial_admin_credentials('admin', 'UmValor!Seguro#7391')
    assert strong_errors == []
