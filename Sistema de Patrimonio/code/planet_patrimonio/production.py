import os
from urllib.parse import urlparse

from flask import redirect, request
from werkzeug.middleware.proxy_fix import ProxyFix


def configure_production(app):
    """Aplica ajustes de produção sem acoplar isso ao app.py principal."""
    if os.getenv('TRUST_PROXY_HEADERS', '1') == '1':
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

    public_base_url = os.getenv('APP_BASE_URL', '').strip().rstrip('/')
    if public_base_url:
        parsed = urlparse(public_base_url)
        if app.config.get('ENV') == 'production' and parsed.scheme != 'https':
            raise ValueError('APP_BASE_URL deve usar HTTPS em produção.')
        app.config['PUBLIC_BASE_URL'] = public_base_url

    force_https = os.getenv('FORCE_HTTPS', '0') == '1'
    app.config['FORCE_HTTPS'] = force_https

    if app.config.get('ENV') == 'production' and force_https and not app.config.get('SESSION_COOKIE_SECURE'):
        app.logger.warning('SESSION_COOKIE_SECURE=1 é recomendado quando HTTPS estiver ativo.')

    @app.before_request
    def enforce_https_in_production():
        if request.path == '/healthz':
            return None
        if not force_https or request.is_secure:
            return None
        return redirect(request.url.replace('http://', 'https://', 1), code=308)
