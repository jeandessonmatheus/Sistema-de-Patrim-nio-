import os
import csv
import io
import json
import time
import logging
import threading
import urllib.request
import smtplib
import ssl
from urllib.parse import urlparse, urljoin
from uuid import uuid4
from datetime import datetime, timedelta, UTC
from email.message import EmailMessage
from flask import Flask, render_template, redirect, url_for, request, flash, abort, send_from_directory, jsonify, Response, session
from werkzeug.utils import secure_filename
from werkzeug.datastructures import FileStorage
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from itsdangerous import URLSafeTimedSerializer, SignatureExpired, BadSignature
from sqlalchemy import func, text, or_
try:
    from flask_migrate import Migrate
except Exception:
    Migrate = None
try:
    from dotenv import load_dotenv
except Exception:
    def load_dotenv():
        return False
from models import (
    db, User, Role, Permission, Setor, Log, Categoria, Ativo,
    AtivoImagem, AtivoHistorico, OrdemServico, AtivoTransferencia,
    OrdemServicoChecklist, OrdemServicoAnexo, OrdemServicoLaudo,
    LoginAttemptState, RateLimitBucket
)
from decorators import permission_required, role_required
from api_blueprint import api_bp
from services import PatrimonioService
from alerts_service import (
    os_urgentes as filter_os_urgentes,
    os_atrasadas as filter_os_atrasadas,
    count_os_criticas,
    build_alertas_operacionais
)
from admin_blueprint import admin_bp
from observability import RequestMetrics
import audit

# Carrega variáveis de ambiente de um .env local (quando existir).
load_dotenv()

# Configuração de upload de imagens
UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
LOGIN_ATTEMPT_WINDOW_MINUTES = int(os.getenv('LOGIN_ATTEMPT_WINDOW_MINUTES', '15'))
LOGIN_ATTEMPT_MAX_TRIES = int(os.getenv('LOGIN_ATTEMPT_MAX_TRIES', '5'))
PASSWORD_MIN_LEN = int(os.getenv('PASSWORD_MIN_LEN', '8'))
PENDING_OS_STATUSES = ['aberta', 'em_andamento', 'aguardando_peca']
REQUEST_METRICS = RequestMetrics()
_ALERT_LOCK = threading.Lock()
_LAST_500_ALERT_TS = 0.0
SMTP_REQUIRED_KEYS = ('SMTP_HOST',)
ASSET_EXTRA_COLUMNS = {
    'fornecedor': 'VARCHAR(200)',
    'nota_fiscal': 'VARCHAR(100)',
    'valor_compra': 'NUMERIC(12, 2)',
    'data_compra': 'DATE',
    'garantia_ate': 'DATE',
    'vida_util_meses': 'INTEGER'
}

# Configuração do Flask
app = Flask(__name__)

# Validar SECRET_KEY - obrigatória em produção
secret_key = os.getenv('SECRET_KEY')
if not secret_key or len(secret_key) < 32:
    if os.getenv('FLASK_ENV', 'development') == 'production':
        raise ValueError('ERROR: SECRET_KEY must be set and be at least 32 characters in production!')
    import secrets
    secret_key = secrets.token_hex(32)
    print('AVISO: SECRET_KEY gerada automaticamente. Configure uma variável de ambiente SECRET_KEY para produção!')
app.config['SECRET_KEY'] = secret_key
# Configuração para recuperação de senha
password_reset_serializer = URLSafeTimedSerializer(secret_key)
PASSWORD_RESET_TOKEN_EXPIRES = int(os.getenv('PASSWORD_RESET_TOKEN_EXPIRES_HOURS', '24')) * 3600
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'sqlite:///planet_patrimonio.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = int(os.getenv('MAX_UPLOAD_MB', '16')) * 1024 * 1024  # max por request
app.config['ENV'] = os.getenv('FLASK_ENV', 'development')
app.config['DEBUG'] = os.getenv('FLASK_DEBUG', '0') == '1' and app.config['ENV'] != 'production'
app.config['PREFERRED_URL_SCHEME'] = 'https' if app.config['ENV'] == 'production' else 'http'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = os.getenv('SESSION_COOKIE_SAMESITE', 'Lax')
app.config['SESSION_COOKIE_SECURE'] = os.getenv('SESSION_COOKIE_SECURE', '0') == '1'

# Criar pasta de uploads se não existir
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def allowed_file(filename):
    """Verifica se o arquivo tem uma extensão permitida."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def is_probably_image(file_obj: FileStorage):
    """Valida rapidamente se o arquivo parece ser imagem real."""
    stream = file_obj.stream
    start = stream.tell()
    header = stream.read(512)
    stream.seek(start)
    signatures = [
        header.startswith(b'\x89PNG\r\n\x1a\n'),
        header.startswith(b'\xff\xd8\xff'),  # JPEG
        header.startswith(b'GIF87a') or header.startswith(b'GIF89a'),
        header.startswith(b'RIFF') and b'WEBP' in header[:32]
    ]
    return any(signatures)


def save_uploaded_image(file_obj: FileStorage, prefix: str):
    """Faz hardening do upload e salva com nome único."""
    if not file_obj or file_obj.filename == '':
        raise ValueError('Arquivo não enviado.')
    if not allowed_file(file_obj.filename):
        raise ValueError('Formato inválido. Use: png, jpg, jpeg, gif ou webp.')
    if file_obj.mimetype and not file_obj.mimetype.startswith('image/'):
        raise ValueError('Tipo MIME inválido para imagem.')
    if not is_probably_image(file_obj):
        raise ValueError('Arquivo não é uma imagem válida.')

    filename = secure_filename(file_obj.filename)
    extension = filename.rsplit('.', 1)[1].lower()
    unique_name = f'{prefix}_{uuid4().hex}.{extension}'
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], unique_name)
    file_obj.save(filepath)
    return f'uploads/{unique_name}'


def generate_numero_patrimonio():
    """Gera próximo número automático de patrimônio."""
    return PatrimonioService.gerar_numero_patrimonio()


def validate_password_policy(password: str):
    if not password or len(password) < PASSWORD_MIN_LEN:
        return f'Senha deve ter no mínimo {PASSWORD_MIN_LEN} caracteres.'
    if password.isalpha() or password.isdigit():
        return 'Senha deve conter letras e números.'
    return None


def parse_optional_date(value):
    value = (value or '').strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except ValueError:
        return None


def parse_optional_decimal(value):
    value = (value or '').strip()
    if not value:
        return None
    if ',' in value:
        value = value.replace('.', '').replace(',', '.')
    try:
        return round(float(value), 2)
    except ValueError:
        return None


def parse_optional_int(value):
    value = (value or '').strip()
    if not value:
        return None
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except ValueError:
        return None


def utcnow():
    """Retorna UTC ingênuo para compatibilidade com colunas DateTime atuais."""
    return datetime.now(UTC).replace(tzinfo=None)


def _login_attempt_key(username):
    ip = request.remote_addr or 'unknown'
    return f'{ip}:{(username or "").strip().lower()}'


def _consume_rate_limit(scope, key, limit, window_seconds):
    """Incrementa bucket persistente e retorna (allowed, retry_after_seconds)."""
    now = utcnow()
    bucket = RateLimitBucket.query.filter_by(scope=scope, bucket_key=key).first()
    elapsed = 0

    if not bucket:
        bucket = RateLimitBucket(scope=scope, bucket_key=key, window_start=now, count=1)
        db.session.add(bucket)
        db.session.commit()
        return True, 0

    elapsed = (now - bucket.window_start).total_seconds()
    if elapsed >= window_seconds:
        bucket.window_start = now
        bucket.count = 1
    else:
        bucket.count += 1

    db.session.commit()

    if bucket.count > limit:
        retry_after = max(1, int(window_seconds - elapsed))
        return False, retry_after
    return True, 0


def login_locked(username):
    row = LoginAttemptState.query.filter_by(attempt_key=_login_attempt_key(username)).first()
    if not row:
        return False, 0

    now = utcnow()
    if row.blocked_until and now < row.blocked_until:
        remaining = int((row.blocked_until - now).total_seconds())
        return True, remaining

    elapsed_window = now - row.first_attempt_at
    if (row.blocked_until and now >= row.blocked_until) or elapsed_window > timedelta(minutes=LOGIN_ATTEMPT_WINDOW_MINUTES):
        db.session.delete(row)
        db.session.commit()
    return False, 0


def register_login_failure(username):
    key = _login_attempt_key(username)
    now = utcnow()
    row = LoginAttemptState.query.filter_by(attempt_key=key).first()

    if not row:
        row = LoginAttemptState(
            attempt_key=key,
            count=1,
            first_attempt_at=now,
            blocked_until=None
        )
        db.session.add(row)
    else:
        if now - row.first_attempt_at > timedelta(minutes=LOGIN_ATTEMPT_WINDOW_MINUTES):
            row.count = 0
            row.first_attempt_at = now
            row.blocked_until = None
        row.count += 1
        if row.count >= LOGIN_ATTEMPT_MAX_TRIES:
            row.blocked_until = now + timedelta(minutes=LOGIN_ATTEMPT_WINDOW_MINUTES)
    db.session.commit()


def clear_login_failures(username):
    row = LoginAttemptState.query.filter_by(attempt_key=_login_attempt_key(username)).first()
    if row:
        db.session.delete(row)
        db.session.commit()


def is_safe_next_url(target):
    """Validate next URL to prevent open redirect attacks."""
    if not target:
        return False
    # Bloqueia URLs absolutas não-relativas
    if target.startswith('http://') or target.startswith('https://'):
        return False
    # Apenas paths relativos iniciados com /
    if not target.startswith('/'):
        return False
    # Bloqueia protocolo javascript
    if target.lower().startswith('javascript:'):
        return False
    # Validação adicional com urlparse
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ('http', 'https') and ref_url.netloc == test_url.netloc


def send_optional_notification(title, message):
    """Notificação opcional por webhook (email/whatsapp via gateway externo)."""
    webhook = os.getenv('NOTIFY_WEBHOOK_URL', '').strip()
    if not webhook:
        return
    payload = json.dumps({'title': title, 'message': message}).encode('utf-8')
    req = urllib.request.Request(
        webhook,
        data=payload,
        headers={'Content-Type': 'application/json'},
        method='POST'
    )
    try:
        urllib.request.urlopen(req, timeout=3)
    except Exception as exc:
        request_logger.warning(json.dumps({'event': 'notify_failed', 'error': str(exc)}))


def send_whatsapp_webhook(title, message, recipients=None):
    """Envia WhatsApp via gateway configurável por webhook."""
    webhook = os.getenv('WHATSAPP_WEBHOOK_URL', '').strip()
    if not webhook:
        return False
    payload = {
        'title': title,
        'message': message,
        'recipients': recipients or [
            phone.strip() for phone in os.getenv('WHATSAPP_RECIPIENTS', '').split(',') if phone.strip()
        ]
    }
    req = urllib.request.Request(
        webhook,
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST'
    )
    try:
        urllib.request.urlopen(req, timeout=5)
        return True
    except Exception as exc:
        request_logger.warning(json.dumps({'event': 'whatsapp_notify_failed', 'error': str(exc)}))
        return False


def send_operational_notification(title, message, emails=None, whatsapp_recipients=None):
    """Notificação operacional por e-mail, WhatsApp webhook e webhook genérico."""
    sent = False
    target_emails = emails or [
        email.strip() for email in os.getenv('NOTIFY_EMAILS', '').split(',') if email.strip()
    ]
    for email in target_emails:
        sent = send_email_smtp(
            email,
            title,
            message,
            html_body=f'<p>{message}</p>'
        ) or sent
    sent = send_whatsapp_webhook(title, message, whatsapp_recipients) or sent
    send_optional_notification(title, message)
    return sent


def smtp_config_status():
    """Retorna se o SMTP tem a configuração mínima para envio."""
    missing = [key for key in SMTP_REQUIRED_KEYS if not os.getenv(key, '').strip()]
    return len(missing) == 0, missing


def _write_password_recovery_link(to_email, recovery_url):
    """Registra o link localmente quando SMTP não está configurado."""
    instance_dir = app.instance_path
    os.makedirs(instance_dir, exist_ok=True)
    filepath = os.path.join(instance_dir, 'password_recovery_links.log')
    with open(filepath, 'a', encoding='utf-8') as file_obj:
        file_obj.write(
            json.dumps(
                {
                    'time': utcnow().isoformat(),
                    'email': to_email,
                    'url': recovery_url
                },
                ensure_ascii=False
            ) + '\n'
        )
    return filepath


def send_email_smtp(to_email, subject, text_body, html_body=None):
    """Envia e-mail SMTP. Retorna True em sucesso, False em falha/configuração ausente."""
    host = os.getenv('SMTP_HOST', '').strip()
    if not host:
        request_logger.warning(json.dumps({'event': 'smtp_not_configured', 'missing': ['SMTP_HOST']}))
        return False

    try:
        port = int(os.getenv('SMTP_PORT', '587'))
    except ValueError:
        request_logger.warning(json.dumps({'event': 'smtp_invalid_port', 'value': os.getenv('SMTP_PORT')}))
        return False

    sender = os.getenv('SMTP_FROM', os.getenv('SMTP_USER', 'no-reply@localhost')).strip()
    username = os.getenv('SMTP_USER', '').strip()
    password = os.getenv('SMTP_PASSWORD', '')
    use_tls = os.getenv('SMTP_USE_TLS', '1') == '1'
    use_ssl = os.getenv('SMTP_USE_SSL', '0') == '1'
    try:
        timeout = int(os.getenv('SMTP_TIMEOUT_SECONDS', '8'))
    except ValueError:
        timeout = 8

    if not sender or sender == 'no-reply@localhost':
        request_logger.warning(json.dumps({'event': 'smtp_missing_sender'}))
        return False
    if username and not password:
        request_logger.warning(json.dumps({'event': 'smtp_missing_password'}))
        return False

    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = sender
    message['To'] = to_email
    message.set_content(text_body)
    if html_body:
        message.add_alternative(html_body, subtype='html')

    try:
        context = ssl.create_default_context()
        if use_ssl:
            with smtplib.SMTP_SSL(host=host, port=port, timeout=timeout, context=context) as server:
                if username:
                    server.login(username, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host=host, port=port, timeout=timeout) as server:
                if use_tls:
                    server.starttls(context=context)
                if username:
                    server.login(username, password)
                server.send_message(message)
        request_logger.info(json.dumps({'event': 'smtp_send_ok', 'to': to_email, 'host': host}))
        return True
    except Exception as exc:
        request_logger.warning(json.dumps({'event': 'smtp_send_failed', 'to': to_email, 'host': host, 'error': str(exc)}))
        return False

# Inicialização do banco de dados
db.init_app(app)
if Migrate:
    migrate = Migrate(app, db)
else:
    migrate = None
app.register_blueprint(api_bp)
app.register_blueprint(admin_bp)

# Inicialização do sistema de auditoria global
audit.init_audit_system(app)

# Configuração do Flask-Login
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Por favor, faça login para acessar esta página.'
login_manager.login_message_category = 'info'

request_logger = logging.getLogger('planet.request')
if not request_logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(message)s'))
    request_logger.addHandler(handler)
request_logger.setLevel(logging.INFO)


@app.before_request
def before_request_context():
    request._start_time = time.time()
    request._request_id = request.headers.get('X-Request-ID') or uuid4().hex


@app.after_request
def after_request_context(response):
    duration_ms = int((time.time() - getattr(request, '_start_time', time.time())) * 1000)
    request_id = getattr(request, '_request_id', uuid4().hex)
    payload = {
        'ts': utcnow().isoformat(),
        'request_id': request_id,
        'ip': request.remote_addr,
        'method': request.method,
        'path': request.path,
        'status': response.status_code,
        'duration_ms': duration_ms,
        'user_id': current_user.id if getattr(current_user, 'is_authenticated', False) else None
    }
    request_logger.info(json.dumps(payload, ensure_ascii=False))
    REQUEST_METRICS.observe(path=request.path, status=response.status_code, duration_ms=duration_ms)
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
    response.headers.setdefault('X-Request-ID', request_id)
    response.headers.setdefault(
        'Content-Security-Policy',
        "default-src 'self'; "
        "img-src 'self' data: https://cdn.jsdelivr.net; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "font-src 'self' data: https://cdn.jsdelivr.net;"
    )
    if app.config.get('SESSION_COOKIE_SECURE'):
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')

    if response.status_code >= 500 and os.getenv('NOTIFY_ON_5XX', '1') == '1':
        cooldown_seconds = int(os.getenv('NOTIFY_5XX_COOLDOWN_SECONDS', '300'))
        global _LAST_500_ALERT_TS
        now_ts = time.time()
        with _ALERT_LOCK:
            if now_ts - _LAST_500_ALERT_TS >= cooldown_seconds:
                _LAST_500_ALERT_TS = now_ts
                send_optional_notification(
                    title='Alerta 5XX no Sistema de Patrimonio',
                    message=f"Erro {response.status_code} em {request.path} (request_id={request_id})"
                )
    return response


@app.context_processor
def inject_csrf_token():
    token = session.get('_csrf_token')
    if not token:
        token = uuid4().hex
        session['_csrf_token'] = token
    return {'csrf_token': token}


@app.context_processor
def inject_alert_badges():
    try:
        return {'alert_badges': _build_alert_badges()}
    except Exception:
        return {'alert_badges': {'ordens': 0, 'transferencias': 0, 'total': 0, 'transferencia_horas': int(os.getenv('ALERTA_TRANSFERENCIA_HORAS', '24'))}}


@app.before_request
def csrf_protect():
    if request.method in ['POST', 'PUT', 'PATCH', 'DELETE']:
        if request.path.startswith('/api/'):
            return
        session_token = session.get('_csrf_token')
        form_token = request.form.get('csrf_token')
        if not session_token or not form_token or session_token != form_token:
            abort(400, description='CSRF token inválido.')


@app.before_request
def sensitive_rate_limit_protect():
    if request.method != 'POST':
        return

    limits = {
        '/login': (
            'web_login',
            int(os.getenv('WEB_LOGIN_RATE_LIMIT', '12')),
            int(os.getenv('WEB_LOGIN_RATE_WINDOW_SECONDS', '60'))
        ),
        '/esqueceu-senha': (
            'web_password_recovery',
            int(os.getenv('WEB_PASSWORD_RECOVERY_RATE_LIMIT', '6')),
            int(os.getenv('WEB_PASSWORD_RECOVERY_RATE_WINDOW_SECONDS', '300'))
        ),
        '/api/login': (
            'api_login',
            int(os.getenv('API_LOGIN_RATE_LIMIT', '20')),
            int(os.getenv('API_LOGIN_RATE_WINDOW_SECONDS', '60'))
        ),
        '/api/v1/login': (
            'api_login',
            int(os.getenv('API_LOGIN_RATE_LIMIT', '20')),
            int(os.getenv('API_LOGIN_RATE_WINDOW_SECONDS', '60'))
        ),
        '/api/refresh': (
            'api_refresh',
            int(os.getenv('API_REFRESH_RATE_LIMIT', '40')),
            int(os.getenv('API_REFRESH_RATE_WINDOW_SECONDS', '60'))
        ),
        '/api/v1/refresh': (
            'api_refresh',
            int(os.getenv('API_REFRESH_RATE_LIMIT', '40')),
            int(os.getenv('API_REFRESH_RATE_WINDOW_SECONDS', '60'))
        ),
        '/api/session-token': (
            'api_session_token',
            int(os.getenv('API_SESSION_TOKEN_RATE_LIMIT', '30')),
            int(os.getenv('API_SESSION_TOKEN_RATE_WINDOW_SECONDS', '60'))
        ),
        '/api/v1/session-token': (
            'api_session_token',
            int(os.getenv('API_SESSION_TOKEN_RATE_LIMIT', '30')),
            int(os.getenv('API_SESSION_TOKEN_RATE_WINDOW_SECONDS', '60'))
        )
    }
    config = limits.get(request.path)
    if not config:
        return

    scope, limit, window = config
    key = request.remote_addr or 'unknown'
    allowed, retry_after = _consume_rate_limit(scope=scope, key=key, limit=limit, window_seconds=window)
    if allowed:
        return

    if request.path.startswith('/api/'):
        response = jsonify({
            'error': 'Muitas requisições. Tente novamente em instantes.',
            'retry_after_seconds': retry_after
        })
        response.status_code = 429
        response.headers['Retry-After'] = str(retry_after)
        return response

    abort(429, description=f'Muitas tentativas. Tente novamente em {retry_after} segundos.')


@login_manager.user_loader
def load_user(user_id):
    """Carrega o usuário pelo ID."""
    return db.session.get(User, int(user_id))


def get_or_404(model, pk):
    obj = db.session.get(model, pk)
    if obj is None:
        abort(404)
    return obj


def _responsavel_setor_ids():
    if not getattr(current_user, 'is_authenticated', False):
        return []
    return [s.id for s in Setor.query.filter(
        or_(Setor.responsavel_id == current_user.id, Setor.responsaveis.any(User.id == current_user.id))
    ).all()]


def _is_global_asset_viewer():
    if not getattr(current_user, 'is_authenticated', False):
        return False
    return (
        current_user.has_role('super_admin') or
        current_user.has_role('admin') or
        current_user.has_permission('visualizar_todos_ativos')
    )


def _apply_ativo_scope(query):
    """Restringe visualização de ativos para responsáveis de setor não-admin."""
    if _is_global_asset_viewer():
        return query
    setor_ids = _responsavel_setor_ids()
    if setor_ids:
        return query.filter(Ativo.setor_id.in_(setor_ids))
    return query.filter(False)


def _can_view_ativo(ativo: Ativo):
    if _is_global_asset_viewer():
        return True
    setor_ids = _responsavel_setor_ids()
    if setor_ids:
        return ativo.setor_id in setor_ids
    return False


def _apply_os_scope(query):
    if _is_global_asset_viewer():
        return query
    setor_ids = _responsavel_setor_ids()
    if setor_ids:
        return query.join(Ativo, OrdemServico.ativo_id == Ativo.id).filter(Ativo.setor_id.in_(setor_ids))
    return query.filter(False)


def _can_view_os(ordem: OrdemServico):
    if not ordem or not ordem.ativo:
        return _is_global_asset_viewer()
    return _can_view_ativo(ordem.ativo)


def _safe_json_loads(payload):
    if not payload:
        return {}
    try:
        data = json.loads(payload)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _build_ativo_timeline(ativo: Ativo, tipo_evento='todos', periodo='30'):
    eventos = []
    now = utcnow()
    dias_map = {'7': 7, '30': 30, '90': 90}
    limite_data = None
    if periodo in dias_map:
        limite_data = now - timedelta(days=dias_map[periodo])

    def in_period(data):
        if not data:
            return False
        if not limite_data:
            return True
        return data >= limite_data

    def add_event(data, categoria, titulo, usuario=None, detalhes=None):
        if not data or not in_period(data):
            return
        if tipo_evento not in ['todos', categoria]:
            return
        eventos.append({
            'data': data,
            'categoria': categoria,
            'titulo': titulo,
            'usuario': usuario or 'Sistema',
            'detalhes': detalhes or []
        })

    historico_excluir = {
        'solicitar_transferencia',
        'transferencia_aceita',
        'transferencia_rejeitada',
        'abrir_os',
        'finalizar_os',
        'os_finalizada',
        'os_cancelada'
    }
    historicos = AtivoHistorico.query.filter_by(ativo_id=ativo.id).order_by(AtivoHistorico.timestamp.desc()).all()
    for h in historicos:
        if h.acao in historico_excluir:
            continue
        dados_novos = _safe_json_loads(h.dados_novos)
        detalhes = []
        if dados_novos.get('status'):
            detalhes.append(f"Status: {dados_novos.get('status')}")
        if dados_novos.get('setor_destino'):
            detalhes.append(f"Setor destino: {dados_novos.get('setor_destino')}")
        if dados_novos.get('motivo'):
            detalhes.append(f"Motivo: {dados_novos.get('motivo')}")
        add_event(
            h.timestamp,
            'ativo',
            f"Ativo: {h.acao.replace('_', ' ').title()}",
            h.usuario.username if h.usuario else None,
            detalhes
        )

    ordens = OrdemServico.query.filter_by(ativo_id=ativo.id).order_by(OrdemServico.data_abertura.desc()).all()
    for os_item in ordens:
        add_event(
            os_item.data_abertura,
            'os',
            f"OS {os_item.numero_os}: Abertura",
            os_item.usuario_abertura.username if os_item.usuario_abertura else None,
            [
                f"Prioridade: {os_item.prioridade}",
                f"Status inicial: {os_item.status}",
                f"Descrição: {os_item.descricao_problema or '-'}"
            ]
        )
        if os_item.data_fechamento:
            add_event(
                os_item.data_fechamento,
                'os',
                f"OS {os_item.numero_os}: {os_item.status.replace('_', ' ').title()}",
                os_item.usuario_fechamento.username if os_item.usuario_fechamento else None,
                [
                    f"Técnico: {os_item.tecnico.username if os_item.tecnico else '-'}",
                    f"Status final: {os_item.status}"
                ]
            )

    transferencias = AtivoTransferencia.query.filter_by(ativo_id=ativo.id).order_by(AtivoTransferencia.created_at.desc()).all()
    for t in transferencias:
        add_event(
            t.created_at,
            'transferencia',
            "Transferência: Realizada",
            t.usuario.username if t.usuario else None,
            [
                f"Origem: {t.setor_origem.nome if t.setor_origem else '-'}",
                f"Destino: {t.setor_destino.nome if t.setor_destino else '-'}",
                f"Motivo: {t.motivo or '-'}"
            ]
        )
        if t.status in ['aceita', 'rejeitada'] and t.aprovado_em:
            detalhes = [
                f"Destino: {t.setor_destino.nome if t.setor_destino else '-'}",
                f"Status: {t.status}"
            ]
            if t.rejeicao_motivo:
                detalhes.append(f"Motivo rejeição: {t.rejeicao_motivo}")
            add_event(
                t.aprovado_em,
                'transferencia',
                f"Transferência: {t.status.title()}",
                t.aprovado_por.username if t.aprovado_por else None,
                detalhes
            )

    eventos.sort(key=lambda e: e['data'], reverse=True)
    return eventos


def _can_request_transfer():
    if not getattr(current_user, 'is_authenticated', False):
        return False
    if current_user.has_role('super_admin') or current_user.has_role('admin'):
        return True
    if current_user.has_permission('solicitar_transferencia') or current_user.has_permission('transferir_setor'):
        return True
    return len(_responsavel_setor_ids()) > 0


def _can_approve_transfer(transferencia: AtivoTransferencia):
    if not getattr(current_user, 'is_authenticated', False):
        return False
    if current_user.has_role('super_admin') or current_user.has_role('admin'):
        return True
    if not (current_user.has_permission('aprovar_transferencia') or current_user.has_permission('transferir_setor')):
        return False
    if not transferencia.setor_destino:
        return False
    return current_user.id in transferencia.setor_destino.responsavel_ids


def _transferencias_pendentes_query_for_user():
    query = AtivoTransferencia.query.filter_by(status='solicitada')
    if _is_global_asset_viewer():
        return query
    return query.join(Setor, AtivoTransferencia.setor_destino_id == Setor.id).filter(
        or_(Setor.responsavel_id == current_user.id, Setor.responsaveis.any(User.id == current_user.id))
    )


def _build_alert_badges():
    default = {
        'ordens': 0,
        'transferencias': 0,
        'total': 0,
        'transferencia_horas': int(os.getenv('ALERTA_TRANSFERENCIA_HORAS', '24'))
    }
    if not getattr(current_user, 'is_authenticated', False):
        return default

    transferencia_horas = int(os.getenv('ALERTA_TRANSFERENCIA_HORAS', '24'))
    limite_confirmacao = utcnow() - timedelta(hours=transferencia_horas)
    ordens = 0
    transferencias = 0

    if current_user.has_permission('acessar_ordens_servico'):
        os_pendentes = _apply_os_scope(
            OrdemServico.query.filter(OrdemServico.status.in_(PENDING_OS_STATUSES))
        ).all()
        ordens = count_os_criticas(os_pendentes)

    if current_user.has_permission('acessar_transferencias'):
        transferencias = _transferencias_pendentes_query_for_user().filter(
            AtivoTransferencia.created_at <= limite_confirmacao
        ).count()

    return {
        'ordens': ordens,
        'transferencias': transferencias,
        'total': ordens + transferencias,
        'transferencia_horas': transferencia_horas
    }


def _home_endpoint_for_user(user):
    """Retorna a melhor rota inicial conforme permissões de aba do usuário."""
    if not user:
        return 'login'
    if user.has_permission('acessar_dashboard'):
    return 'dashboard'


def _format_money(value):
    if value is None:
        return '-'
    return f'R$ {float(value):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _date_br(value):
    if not value:
        return '-'
    return value.strftime('%d/%m/%Y')


def _datetime_br(value):
    if not value:
        return '-'
    return value.strftime('%d/%m/%Y %H:%M')


def _pdf_table_report(title, headers, rows, filename):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    except Exception:
        return Response('Biblioteca de PDF indisponível.', status=501, mimetype='text/plain')

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    styles = getSampleStyleSheet()
    story = [
        Paragraph(title, styles['Title']),
        Paragraph(f'Gerado em {_datetime_br(utcnow())}', styles['Normal']),
        Spacer(1, 12)
    ]
    data = [headers] + rows
    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f3460')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#d0d5dd')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f8fafc')]),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    story.append(table)
    doc.build(story)
    buffer.seek(0)
    return Response(
        buffer.getvalue(),
        mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename={filename}'}
    )
    if user.has_permission('acessar_ativos'):
        return 'ativos'
    if user.has_permission('acessar_transferencias'):
        return 'transferencias'
    if user.has_permission('acessar_ordens_servico'):
        return 'ordens_servico'
    if user.has_permission('acessar_setores') and user.has_permission('gerenciar_setores'):
        return 'setores'
    if user.has_permission('acessar_usuarios') and user.has_permission('gerenciar_usuarios'):
        return 'usuarios'
    if user.has_permission('acessar_historico_usuarios') and user.has_permission('gerenciar_usuarios'):
        return 'historico_usuarios'
    return 'logout'


@app.errorhandler(400)
def bad_request(error):
    if request.path.startswith('/api/'):
        return jsonify({'error': str(error)}), 400
    return render_template('error_400.html', error=error), 400


@app.errorhandler(403)
def forbidden(error):
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Acesso negado'}), 403
    return render_template('error_403.html', error=error), 403


@app.errorhandler(404)
def not_found(error):
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Não encontrado'}), 404
    return render_template('error_404.html', error=error), 404


@app.errorhandler(429)
def too_many_requests(error):
    if request.path.startswith('/api/'):
        retry_after = getattr(error, 'retry_after', None)
        payload = {'error': 'Muitas requisições'}
        if retry_after:
            payload['retry_after_seconds'] = retry_after
        return jsonify(payload), 429
    return render_template('error_400.html', error=error), 429


@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Erro interno'}), 500
    return render_template('error_500.html', error=error), 500


# Criar banco de dados e usuário padrão
def init_db():
    """Inicializa o banco de dados e cria usuário padrão."""
    with app.app_context():
        db.create_all()
        # Migração leve para manter compatibilidade com bases SQLite antigas.
        try:
            user_cols = [row[1] for row in db.session.execute(text("PRAGMA table_info('user')")).fetchall()]
            if 'ativo' not in user_cols:
                db.session.execute(text("ALTER TABLE user ADD COLUMN ativo BOOLEAN DEFAULT 1"))
            if 'desativado_em' not in user_cols:
                db.session.execute(text('ALTER TABLE user ADD COLUMN desativado_em DATETIME'))
            if 'motivo_desativacao' not in user_cols:
                db.session.execute(text('ALTER TABLE user ADD COLUMN motivo_desativacao VARCHAR(255)'))
            if 'excluido' not in user_cols:
                db.session.execute(text("ALTER TABLE user ADD COLUMN excluido BOOLEAN DEFAULT 0"))
            if 'excluido_em' not in user_cols:
                db.session.execute(text('ALTER TABLE user ADD COLUMN excluido_em DATETIME'))
            db.session.execute(text("UPDATE user SET ativo = 1 WHERE ativo IS NULL"))
            db.session.execute(text("UPDATE user SET excluido = 0 WHERE excluido IS NULL"))

            setor_cols = [row[1] for row in db.session.execute(text("PRAGMA table_info('setor')")).fetchall()]
            if 'responsavel_id' not in setor_cols:
                db.session.execute(text('ALTER TABLE setor ADD COLUMN responsavel_id INTEGER'))
            db.session.execute(text(
                'CREATE TABLE IF NOT EXISTS setor_responsaveis ('
                'setor_id INTEGER NOT NULL, '
                'user_id INTEGER NOT NULL, '
                'PRIMARY KEY (setor_id, user_id), '
                'FOREIGN KEY(setor_id) REFERENCES setor(id), '
                'FOREIGN KEY(user_id) REFERENCES user(id)'
                ')'
            ))
            db.session.execute(text(
                'INSERT OR IGNORE INTO setor_responsaveis (setor_id, user_id) '
                'SELECT id, responsavel_id FROM setor WHERE responsavel_id IS NOT NULL'
            ))

            transferencia_cols = [row[1] for row in db.session.execute(text("PRAGMA table_info('ativo_transferencia')")).fetchall()]
            if 'status' not in transferencia_cols:
                db.session.execute(text("ALTER TABLE ativo_transferencia ADD COLUMN status VARCHAR(30) DEFAULT 'solicitada'"))
            if 'aprovado_por_id' not in transferencia_cols:
                db.session.execute(text('ALTER TABLE ativo_transferencia ADD COLUMN aprovado_por_id INTEGER'))
            if 'aprovado_em' not in transferencia_cols:
                db.session.execute(text('ALTER TABLE ativo_transferencia ADD COLUMN aprovado_em DATETIME'))
            if 'rejeicao_motivo' not in transferencia_cols:
                db.session.execute(text('ALTER TABLE ativo_transferencia ADD COLUMN rejeicao_motivo TEXT'))
            if 'foto_origem_path' not in transferencia_cols:
                db.session.execute(text('ALTER TABLE ativo_transferencia ADD COLUMN foto_origem_path VARCHAR(255)'))
            db.session.execute(text("UPDATE ativo_transferencia SET status = 'aceita' WHERE status IS NULL OR status = ''"))

            ativo_cols = [row[1] for row in db.session.execute(text("PRAGMA table_info('ativo')")).fetchall()]
            for col_name, col_type in ASSET_EXTRA_COLUMNS.items():
                if col_name not in ativo_cols:
                    db.session.execute(text(f'ALTER TABLE ativo ADD COLUMN {col_name} {col_type}'))

            db.session.commit()
        except Exception:
            db.session.rollback()
        
        # Criar permissões obrigatórias do sistema
        permissions_data = [
            {'name': 'acessar_dashboard', 'description': 'Acessar aba Dashboard'},
            {'name': 'acessar_ativos', 'description': 'Acessar aba Ativos'},
            {'name': 'acessar_transferencias', 'description': 'Acessar aba Transferências'},
            {'name': 'acessar_ordens_servico', 'description': 'Acessar aba Ordens de Serviço'},
            {'name': 'acessar_usuarios', 'description': 'Acessar aba Usuários'},
            {'name': 'acessar_setores', 'description': 'Acessar aba Setores'},
            {'name': 'acessar_historico_usuarios', 'description': 'Acessar aba Histórico de Usuário'},
            {'name': 'visualizar_ativo', 'description': 'Visualizar ativos do sistema'},
            {'name': 'visualizar_todos_ativos', 'description': 'Visualizar ativos de todos os setores'},
            {'name': 'criar_ativo', 'description': 'Criar novos ativos'},
            {'name': 'editar_ativo', 'description': 'Editar ativos existentes'},
            {'name': 'deletar_ativo', 'description': 'Deletar ativos do sistema'},
            {'name': 'excluir_ativo', 'description': 'Excluir ativos do sistema'},
            {'name': 'excluir_foto', 'description': 'Excluir fotos de ativos'},
            {'name': 'solicitar_transferencia', 'description': 'Solicitar transferência de ativos'},
            {'name': 'aprovar_transferencia', 'description': 'Aprovar/rejeitar transferência de ativos'},
            {'name': 'baixar_ativo', 'description': 'Realizar baixa de ativo com motivo'},
            {'name': 'abrir_os', 'description': 'Abrir ordens de serviço'},
            {'name': 'finalizar_os', 'description': 'Finalizar ordens de serviço'},
            {'name': 'gerenciar_checklist_os', 'description': 'Gerenciar checklist técnico de OS'},
            {'name': 'gerar_laudo_os', 'description': 'Gerar laudo técnico de OS'},
            {'name': 'adicionar_usuario', 'description': 'Adicionar novos usuários'},
            {'name': 'gerenciar_usuarios', 'description': 'Gerenciar usuários do sistema'},
            {'name': 'criar_setor', 'description': 'Criar novos setores'},
            {'name': 'gerenciar_setores', 'description': 'Gerenciar setores do sistema'},
            {'name': 'gerenciar_permissoes', 'description': 'Gerenciar permissões do sistema'},
            {'name': 'gerenciar_roles', 'description': 'Gerenciar papéis/perfis de acesso'}
        ]

        
        permissions = {}
        for perm_data in permissions_data:
            perm = Permission.query.filter_by(name=perm_data['name']).first()
            if not perm:
                perm = Permission(name=perm_data['name'], description=perm_data['description'])
                db.session.add(perm)
            permissions[perm_data['name']] = perm
        
        # Criar papéis (roles) do sistema
        roles_data = {
            'super_admin': ['acessar_dashboard', 'acessar_ativos', 'acessar_transferencias', 'acessar_ordens_servico', 'acessar_usuarios', 'acessar_setores', 'acessar_historico_usuarios', 'visualizar_ativo', 'visualizar_todos_ativos', 'criar_ativo', 'editar_ativo', 'deletar_ativo', 'excluir_ativo', 'excluir_foto', 'solicitar_transferencia', 'aprovar_transferencia', 'baixar_ativo', 'abrir_os', 'finalizar_os', 'gerenciar_checklist_os', 'gerar_laudo_os', 'adicionar_usuario', 'gerenciar_usuarios', 'criar_setor', 'gerenciar_setores', 'gerenciar_permissoes', 'gerenciar_roles'],
            'admin': ['acessar_dashboard', 'acessar_ativos', 'acessar_transferencias', 'acessar_ordens_servico', 'acessar_usuarios', 'acessar_setores', 'acessar_historico_usuarios', 'visualizar_ativo', 'visualizar_todos_ativos', 'criar_ativo', 'editar_ativo', 'deletar_ativo', 'excluir_ativo', 'excluir_foto', 'solicitar_transferencia', 'aprovar_transferencia', 'baixar_ativo', 'abrir_os', 'finalizar_os', 'gerenciar_checklist_os', 'gerar_laudo_os', 'adicionar_usuario', 'gerenciar_usuarios', 'criar_setor', 'gerenciar_setores'],
            'usuario': ['acessar_dashboard', 'acessar_ativos', 'acessar_transferencias', 'acessar_ordens_servico', 'visualizar_ativo', 'abrir_os', 'solicitar_transferencia', 'aprovar_transferencia']
        }

        
        roles = {}
        for role_name, perms in roles_data.items():
            role = Role.query.filter_by(name=role_name).first()
            if not role:
                role = Role(name=role_name, description=f'Perfil {role_name}')
                db.session.add(role)
                db.session.flush()
            
            # Adicionar permissões ao perfil
            for perm_name in perms:
                if perm_name in permissions:
                    if permissions[perm_name] not in role.permissions:
                        role.permissions.append(permissions[perm_name])
            
            roles[role_name] = role

        # Compatibilidade: aplica pacote completo também para papéis legados equivalentes.
        legacy_super_roles = Role.query.filter(Role.name.in_(['Super Administrador', 'super administrador'])).all()
        for legacy_role in legacy_super_roles:
            for perm_name in roles_data['super_admin']:
                if perm_name in permissions and permissions[perm_name] not in legacy_role.permissions:
                    legacy_role.permissions.append(permissions[perm_name])

        # Remove permissão legada dos perfis padrão (compatibilidade com bases antigas).
        legacy_transfer = Permission.query.filter_by(name='transferir_setor').first()
        if legacy_transfer:
            for role_name in ['super_admin', 'admin', 'usuario']:
                role = roles.get(role_name)
                if role and legacy_transfer in role.permissions:
                    role.permissions.remove(legacy_transfer)
        
        db.session.commit()
        
        # Criar categorias padrão
        categorias_default = [
            'Computador',
            'Notebook',
            'Impressora',
            'Monitor',
            'Móvel',
            'Veículo',
            'Equipamento de Rede',
            'Telefone',
            'Clivador Instalação',
            'Clivador Precisão',
            'Máquina de Fusão',
            'Outro'
        ]
        for cat_nome in categorias_default:
            if not Categoria.query.filter_by(nome=cat_nome).first():
                cat = Categoria(nome=cat_nome, descricao=f'Categoria {cat_nome}')
                db.session.add(cat)
        
        db.session.commit()
        
        # SEGURANÇA: Criação de usuário admin via variáveis de ambiente
        # Configure ADMIN_USERNAME, ADMIN_PASSWORD e ADMIN_EMAIL no arquivo .env
        admin_username = os.getenv('ADMIN_USERNAME', '').strip()
        admin_password = os.getenv('ADMIN_PASSWORD', '').strip()

        if admin_username and admin_password:
            # Criar admin via variáveis de ambiente (recomendado)
            if not User.query.filter_by(username=admin_username).first():
                admin = User(
                    username=admin_username,
                    email=os.getenv('ADMIN_EMAIL', f'{admin_username}@planetpatrimonio.com')
                )
                admin.set_password(admin_password)
                # Verifica se deve ser super_admin
                admin_role = roles.get('super_admin') if os.getenv('ADMIN_IS_SUPER_ADMIN', '').lower() == 'true' else roles.get('admin')
                if admin_role:
                    admin.roles.append(admin_role)
                db.session.add(admin)
                db.session.commit()
                print(f'Usuário admin criado via variáveis de ambiente: {admin_username}')
        elif User.query.count() == 0:
            print('AVISO DE SEGURANÇA: Nenhum usuário encontrado e criação automática de admin está desabilitada.')
            print('Configure ADMIN_USERNAME e ADMIN_PASSWORD no arquivo .env para inicializar o primeiro acesso.')


# Garante sincronização mínima do banco e permissões também em execuções via
# `flask run`/WSGI (não apenas quando app.py é executado diretamente).
if os.getenv('AUTO_INIT_DB', '1') == '1':
    try:
        init_db()
    except Exception as exc:
        request_logger.warning(json.dumps({'event': 'init_db_failed', 'error': str(exc)}))

# Rotas
@app.route('/healthz')
def healthz():
    """Healthcheck operacional para monitoração externa."""
    db_ok = True
    try:
        db.session.execute(text('SELECT 1'))
    except Exception:
        db_ok = False
    status = 200 if db_ok else 503
    return jsonify({
        'status': 'ok' if db_ok else 'degraded',
        'service': 'planet_patrimonio',
        'time': utcnow().isoformat(),
        'db_ok': db_ok
    }), status


@app.route('/ops/metrics')
@login_required
def ops_metrics():
    """Métricas básicas em JSON para operação."""
    if not (current_user.has_role('super_admin') or current_user.has_role('admin')):
        abort(403)
    snapshot = REQUEST_METRICS.snapshot()
    return jsonify({
        'status': 'ok',
        'metrics': snapshot,
        'generated_at': utcnow().isoformat()
    })


@app.route('/relatorios/ativos.pdf')
@login_required
@permission_required('acessar_ativos')
def relatorio_ativos_pdf():
    ativos_rel = _apply_ativo_scope(Ativo.query.filter(Ativo.excluido == False)).order_by(Ativo.numero_patrimonio).all()
    rows = [[
        a.numero_patrimonio,
        a.nome,
        a.categoria.nome if a.categoria else '-',
        a.setor.nome if a.setor else '-',
        a.status,
        a.fornecedor or '-',
        a.nota_fiscal or '-',
        _format_money(a.valor_compra),
        _format_money(a.valor_atual_estimado),
        f'{a.depreciacao_percentual}%'
    ] for a in ativos_rel]
    return _pdf_table_report(
        'Relatório de Ativos',
        ['Patrimônio', 'Nome', 'Categoria', 'Setor', 'Status', 'Fornecedor', 'NF', 'Compra', 'Valor atual', 'Deprec.'],
        rows,
        'relatorio_ativos.pdf'
    )


@app.route('/relatorios/inventario.pdf')
@login_required
@permission_required('acessar_ativos')
def relatorio_inventario_pdf():
    ativos_rel = _apply_ativo_scope(Ativo.query.filter(Ativo.excluido == False)).order_by(Ativo.setor_id, Ativo.numero_patrimonio).all()
    rows = [[
        a.setor.nome if a.setor else 'Sem setor',
        a.numero_patrimonio,
        a.nome,
        a.status,
        _date_br(a.data_compra),
        _date_br(a.garantia_ate),
        str(a.vida_util_meses or '-'),
        f'{a.depreciacao_percentual}%'
    ] for a in ativos_rel]
    return _pdf_table_report(
        'Inventário Patrimonial',
        ['Setor', 'Patrimônio', 'Nome', 'Status', 'Compra', 'Garantia até', 'Vida útil meses', 'Deprec.'],
        rows,
        'inventario_patrimonial.pdf'
    )


@app.route('/relatorios/ordens-servico.pdf')
@login_required
@permission_required('acessar_ordens_servico')
def relatorio_ordens_pdf():
    ordens_rel = _apply_os_scope(OrdemServico.query).order_by(OrdemServico.data_abertura.desc()).limit(1000).all()
    rows = [[
        o.numero_os,
        o.ativo.numero_patrimonio if o.ativo else '-',
        o.ativo.nome if o.ativo else '-',
        o.prioridade,
        o.status,
        o.tecnico.username if o.tecnico else '-',
        _datetime_br(o.data_abertura),
        _datetime_br(o.data_fechamento),
        'Sim' if o.atrasada else 'Não'
    ] for o in ordens_rel]
    return _pdf_table_report(
        'Relatório de Ordens de Serviço',
        ['OS', 'Patrimônio', 'Ativo', 'Prioridade', 'Status', 'Técnico', 'Abertura', 'Fechamento', 'Atrasada'],
        rows,
        'relatorio_ordens_servico.pdf'
    )


@app.route('/relatorios/transferencias.pdf')
@login_required
@permission_required('acessar_transferencias')
def relatorio_transferencias_pdf():
    query = AtivoTransferencia.query
    if not _is_global_asset_viewer():
        query = query.join(Setor, AtivoTransferencia.setor_destino_id == Setor.id).filter(
            or_(Setor.responsavel_id == current_user.id, Setor.responsaveis.any(User.id == current_user.id))
        )
    transferencias_rel = query.order_by(AtivoTransferencia.created_at.desc()).limit(1000).all()
    rows = [[
        t.ativo.numero_patrimonio if t.ativo else '-',
        t.ativo.nome if t.ativo else '-',
        t.setor_origem.nome if t.setor_origem else '-',
        t.setor_destino.nome if t.setor_destino else '-',
        t.status,
        t.usuario.username if t.usuario else '-',
        _datetime_br(t.created_at),
        _datetime_br(t.aprovado_em)
    ] for t in transferencias_rel]
    return _pdf_table_report(
        'Relatório de Transferências',
        ['Patrimônio', 'Ativo', 'Origem', 'Destino', 'Status', 'Solicitante', 'Solicitada em', 'Decidida em'],
        rows,
        'relatorio_transferencias.pdf'
    )


@app.route('/busca-global')
@login_required
def busca_global():
    """Busca unificada em ativos, ordens, setores, usuários e transferências."""
    termo = (request.args.get('q') or '').strip()
    try:
        limite = int(request.args.get('limite', '10'))
    except ValueError:
        limite = 10
    limite = max(1, min(limite, 50))

    ativos = []
    ordens = []
    setores = []
    usuarios = []
    transferencias = []

    can_ativos = current_user.has_permission('acessar_ativos')
    can_ordens = current_user.has_permission('acessar_ordens_servico')
    can_transferencias = current_user.has_permission('acessar_transferencias')
    can_setores = current_user.has_permission('acessar_setores')
    can_usuarios = current_user.has_permission('acessar_usuarios') and current_user.has_permission('gerenciar_usuarios')

    if termo:
        if can_ativos:
            ativos_query = _apply_ativo_scope(
                Ativo.query.filter(Ativo.excluido == False).filter(
                    or_(
                        Ativo.numero_patrimonio.contains(termo),
                        Ativo.nome.contains(termo),
                        Ativo.marca.contains(termo),
                        Ativo.modelo.contains(termo)
                    )
                )
            )
            ativos = ativos_query.order_by(Ativo.updated_at.desc()).limit(limite).all()

        if can_ordens:
            ordens_query = _apply_os_scope(
                OrdemServico.query.filter(
                    or_(
                        OrdemServico.numero_os.contains(termo),
                        OrdemServico.descricao_problema.contains(termo),
                        OrdemServico.ativo.has(Ativo.nome.contains(termo)),
                        OrdemServico.ativo.has(Ativo.numero_patrimonio.contains(termo))
                    )
                )
            )
            ordens = ordens_query.order_by(OrdemServico.data_abertura.desc()).limit(limite).all()

        if can_setores:
            setores_query = Setor.query.filter(
                or_(
                    Setor.nome.contains(termo),
                    Setor.descricao.contains(termo)
                )
            )
            if not _is_global_asset_viewer():
                setores_query = setores_query.filter(
                    or_(Setor.responsavel_id == current_user.id, Setor.responsaveis.any(User.id == current_user.id))
                )
            setores = setores_query.order_by(Setor.nome.asc()).limit(limite).all()

        if can_usuarios:
            usuarios_query = User.query.filter(User.excluido == False).filter(
                or_(
                    User.username.contains(termo),
                    User.email.contains(termo)
                )
            )
            usuarios = usuarios_query.order_by(User.username.asc()).limit(limite).all()

        if can_transferencias:
            transferencias_query = AtivoTransferencia.query.join(Ativo, AtivoTransferencia.ativo_id == Ativo.id).filter(
                or_(
                    Ativo.numero_patrimonio.contains(termo),
                    Ativo.nome.contains(termo),
                    AtivoTransferencia.status.contains(termo),
                    AtivoTransferencia.motivo.contains(termo)
                )
            )
            if not _is_global_asset_viewer():
                transferencias_query = transferencias_query.join(Setor, AtivoTransferencia.setor_destino_id == Setor.id).filter(
                    or_(Setor.responsavel_id == current_user.id, Setor.responsaveis.any(User.id == current_user.id))
                )
            transferencias = transferencias_query.order_by(AtivoTransferencia.created_at.desc()).limit(limite).all()

    return render_template(
        'busca_global.html',
        termo=termo,
        limite=limite,
        ativos=ativos,
        ordens=ordens,
        setores=setores,
        usuarios=usuarios,
        transferencias=transferencias,
        can_ativos=can_ativos,
        can_ordens=can_ordens,
        can_setores=can_setores,
        can_usuarios=can_usuarios,
        can_transferencias=can_transferencias
    )


@app.route('/')
def index():
    """Página inicial - redireciona para dashboard ou login."""
    if current_user.is_authenticated:
        return redirect(url_for(_home_endpoint_for_user(current_user)))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    """Rota para página de login."""
    if current_user.is_authenticated:
        return redirect(url_for(_home_endpoint_for_user(current_user)))
    
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        locked, seconds_left = login_locked(username)
        if locked:
            flash(f'Muitas tentativas inválidas. Tente novamente em {seconds_left} segundos.', 'danger')
            return render_template('login.html')
        
        user = User.query.filter_by(username=username, excluido=False).first()
        
        if user and not user.ativo:
            flash('Usuário desativado. Procure um administrador.', 'danger')
        elif user and user.check_password(password):
            clear_login_failures(username)
            login_user(user)
            flash('Login realizado com sucesso!', 'success')
            next_page = request.args.get('next')
            if next_page and is_safe_next_url(next_page):
                return redirect(next_page)
            return redirect(url_for(_home_endpoint_for_user(user)))
        else:
            register_login_failure(username)
            flash('Nome de usuário ou senha incorretos.', 'danger')
    
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    """Rota para logout."""
    logout_user()
    flash('Você foi desconectado.', 'info')
    return redirect(url_for('login'))


@app.route('/esqueceu-senha', methods=['GET', 'POST'])
def esqueceu_senha():
    if current_user.is_authenticated:
        return redirect(url_for(_home_endpoint_for_user(current_user)))
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        user = User.query.filter_by(email=email, excluido=False).first()
        if user:
            token = password_reset_serializer.dumps(email, salt='password-recovery-salt')
            recovery_url = url_for('recuperar_senha', token=token, _external=True)
            subject = 'Recuperação de senha - Sistema de Patrimônio'
            text_body = (
                'Recebemos uma solicitação de recuperação de senha.\n\n'
                f'Use este link para redefinir sua senha: {recovery_url}\n\n'
                f'Este link expira em {int(PASSWORD_RESET_TOKEN_EXPIRES / 3600)} hora(s).'
            )
            html_body = (
                '<p>Recebemos uma solicitação de recuperação de senha.</p>'
                f'<p><a href=\"{recovery_url}\">Clique aqui para redefinir sua senha</a></p>'
                f'<p>Este link expira em {int(PASSWORD_RESET_TOKEN_EXPIRES / 3600)} hora(s).</p>'
            )
            email_sent = send_email_smtp(
                to_email=email,
                subject=subject,
                text_body=text_body,
                html_body=html_body
            )
            if not email_sent:
                log_path = _write_password_recovery_link(email, recovery_url)
                request_logger.warning(json.dumps({'event': 'password_recovery_local_link_created', 'path': log_path}))
                if app.config['ENV'] != 'production' or os.getenv('PASSWORD_RECOVERY_SHOW_LINK', '0') == '1':
                    return render_template(
                        'esqueceu_senha.html',
                        email=email,
                        recovery_url=recovery_url,
                        recovery_log_path=log_path
                    )
                flash('Não foi possível enviar o email de recuperação. Verifique as configurações SMTP do sistema.', 'danger')
                return redirect(url_for('esqueceu_senha'))
        flash('Se o email existir em nossa base, você receberá um link de recuperação.', 'success')
        return redirect(url_for('login'))
    return render_template('esqueceu_senha.html')


@app.route('/recuperar-senha/<token>', methods=['GET', 'POST'])
def recuperar_senha(token):
    if current_user.is_authenticated:
        return redirect(url_for(_home_endpoint_for_user(current_user)))
    try:
        email = password_reset_serializer.loads(token, salt='password-recovery-salt', max_age=PASSWORD_RESET_TOKEN_EXPIRES)
    except (SignatureExpired, BadSignature):
        flash('Token de recuperação expirado ou inválido.', 'danger')
        return redirect(url_for('esqueceu_senha'))
    user = User.query.filter_by(email=email, excluido=False).first()
    if not user:
        flash('Usuário não encontrado.', 'danger')
        return redirect(url_for('login'))
    if request.method == 'POST':
        password = request.form.get('password', '').strip()
        confirm_password = request.form.get('confirm_password', '').strip()
        if not password or len(password) < PASSWORD_MIN_LEN:
            flash(f'Senha deve ter no mínimo {PASSWORD_MIN_LEN} caracteres.', 'danger')
            return render_template('recuperar_senha.html', token=token)
        if password != confirm_password:
            flash('As senhas não coincidem.', 'danger')
            return render_template('recuperar_senha.html', token=token)
        if password.isalpha() or password.isdigit():
            flash('Senha deve conter letras e números.', 'danger')
            return render_template('recuperar_senha.html', token=token)
        user.set_password(password)
        db.session.commit()
        flash('Senha redefinida com sucesso! Faça login com sua nova senha.', 'success')
        return redirect(url_for('login'))
    return render_template('recuperar_senha.html', token=token)


@app.route('/dashboard')
@login_required
@permission_required('acessar_dashboard')
def dashboard():
    """Rota para dashboard (protegida)."""
    ativos_scope = _apply_ativo_scope(Ativo.query.filter(Ativo.excluido == False))

    # KPIs operacionais
    total_ativos = ativos_scope.count()
    ativos_baixados = ativos_scope.filter(Ativo.status == 'baixado').count()

    os_pendentes_query = _apply_os_scope(
        OrdemServico.query.filter(OrdemServico.status.in_(PENDING_OS_STATUSES))
    )
    os_pendentes = os_pendentes_query.count()
    ativos_em_manutencao = os_pendentes_query.with_entities(OrdemServico.ativo_id).distinct().count()

    ativos_ids_subq = ativos_scope.with_entities(Ativo.id).subquery()
    transferencias_pendentes = AtivoTransferencia.query.filter(
        AtivoTransferencia.status == 'solicitada',
        AtivoTransferencia.ativo_id.in_(db.session.query(ativos_ids_subq.c.id))
    ).count()

    # Ativos por status
    ativos_por_status = ativos_scope.with_entities(
        Ativo.status,
        func.count(Ativo.id)
    ).group_by(Ativo.status).all()
    status_dict = {status: count for status, count in ativos_por_status}
    
    # Ativos por setor
    ativos_por_setor = ativos_scope.join(Setor, Ativo.setor_id == Setor.id).with_entities(
        Setor.nome,
        func.count(Ativo.id)
    ).group_by(Setor.nome).all()
    setor_dict = {setor: count for setor, count in ativos_por_setor}
    
    # OS abertas
    os_abertas = _apply_os_scope(OrdemServico.query.filter(OrdemServico.status == 'aberta')).count()
    os_backlog = os_pendentes
    
    # OS por prioridade
    os_por_prioridade_query = _apply_os_scope(OrdemServico.query).with_entities(
        OrdemServico.prioridade,
        func.count(OrdemServico.id)
    )
    os_por_prioridade = os_por_prioridade_query.group_by(OrdemServico.prioridade).all()
    prioridade_dict = {prioridade: count for prioridade, count in os_por_prioridade}

    # OS por técnico
    tecnico_counts = _apply_os_scope(
        OrdemServico.query.join(User, OrdemServico.tecnico_id == User.id)
    ).with_entities(User.username, func.count(OrdemServico.id)).group_by(User.username).all()
    tecnico_dict = {username: count for username, count in tecnico_counts if username}

    # MTTR (em horas) das OS finalizadas
    finalizadas_rows = _apply_os_scope(OrdemServico.query.filter(
        OrdemServico.status == 'finalizada',
        OrdemServico.data_fechamento.isnot(None)
    )).with_entities(OrdemServico.data_abertura, OrdemServico.data_fechamento).all()
    if finalizadas_rows:
        total_segundos = sum((fechamento - abertura).total_seconds() for abertura, fechamento in finalizadas_rows)
        mttr_horas = round(total_segundos / len(finalizadas_rows) / 3600, 2)
    else:
        mttr_horas = 0

    # Alertas operacionais
    now = utcnow()
    os_pendentes_all = os_pendentes_query.order_by(OrdemServico.data_abertura.asc()).all()
    os_atrasadas = filter_os_atrasadas(os_pendentes_all)
    os_atrasadas_count = len(os_atrasadas)
    os_urgentes_list = filter_os_urgentes(os_pendentes_all)
    os_urgentes_list.sort(key=lambda o: o.data_abertura or now)
    os_urgentes_count = len(os_urgentes_list)
    os_urgentes = os_urgentes_list[:5]

    alerta_badges = _build_alert_badges()
    transferencia_horas = alerta_badges['transferencia_horas']
    limite_confirmacao = now - timedelta(hours=transferencia_horas)
    transferencias_sem_confirmacao_query = _transferencias_pendentes_query_for_user().filter(
        AtivoTransferencia.created_at <= limite_confirmacao
    )
    transferencias_sem_confirmacao_count = transferencias_sem_confirmacao_query.count()
    transferencias_sem_confirmacao = transferencias_sem_confirmacao_query.order_by(AtivoTransferencia.created_at.asc()).limit(5).all()

    alertas_operacionais = build_alertas_operacionais(
        os_urgentes_count=os_urgentes_count,
        os_atrasadas_count=os_atrasadas_count,
        transferencias_sem_confirmacao_count=transferencias_sem_confirmacao_count,
        transferencia_horas=transferencia_horas,
        ordens_url=url_for('ordens_servico', status='pendentes'),
        ordens_urgentes_url=url_for('ordens_servico', status='pendentes', prioridade='urgente'),
        transferencias_url=url_for('transferencias')
    )

    # KPIs executivos adicionais
    taxa_os_atrasadas = round((os_atrasadas_count / os_pendentes) * 100, 2) if os_pendentes else 0
    pendencias_criticas = os_urgentes_count + os_atrasadas_count + transferencias_sem_confirmacao_count
    
    # Histórico recente (últimos 10 logs)
    historico_recente = Log.query.order_by(Log.data_hora.desc()).limit(10).all()
    
    # Total de usuários
    total_usuarios = User.query.count()
    
    # Total de setores
    total_setores = Setor.query.count()
    
    return render_template('dashboard.html', 
                          user=current_user,
                          total_ativos=total_ativos,
                          ativos_baixados=ativos_baixados,
                          ativos_em_manutencao=ativos_em_manutencao,
                          transferencias_pendentes=transferencias_pendentes,
                          os_pendentes=os_pendentes,
                          status_dict=status_dict,
                          setor_dict=setor_dict,
                          os_abertas=os_abertas,
                          os_backlog=os_backlog,
                          prioridade_dict=prioridade_dict,
                          tecnico_dict=tecnico_dict,
                          mttr_horas=mttr_horas,
                          os_atrasadas=os_atrasadas,
                          os_atrasadas_count=os_atrasadas_count,
                          os_urgentes=os_urgentes,
                          os_urgentes_count=os_urgentes_count,
                          transferencia_horas=transferencia_horas,
                          transferencias_sem_confirmacao=transferencias_sem_confirmacao,
                          transferencias_sem_confirmacao_count=transferencias_sem_confirmacao_count,
                          alertas_operacionais=alertas_operacionais,
                          taxa_os_atrasadas=taxa_os_atrasadas,
                          pendencias_criticas=pendencias_criticas,
                          historico_recente=historico_recente,
                          total_usuarios=total_usuarios,
                          total_setores=total_setores)

# Rotas de Gerenciamento de Usuários
@app.route('/usuarios')
@login_required
@permission_required('acessar_usuarios')
@permission_required('gerenciar_usuarios')
def usuarios():
    """Rota para listar usuários."""
    users = User.query.filter_by(excluido=False).all()
    roles = Role.query.all()
    permissoes = Permission.query.order_by(Permission.name).all()
    
    # Histórico recente (últimos 10 logs)
    historico_recente = Log.query.order_by(Log.data_hora.desc()).limit(10).all()
    
    return render_template('usuarios.html', users=users, roles=roles, permissoes=permissoes, historico_recente=historico_recente)

@app.route('/usuarios/criar', methods=['POST'])
@login_required
@permission_required('gerenciar_usuarios')
def criar_usuario():
    """Rota para criar novo usuário."""
    username = request.form.get('username')
    email = request.form.get('email')
    password = request.form.get('password')
    role_id = request.form.get('role_id')
    permissoes_selecionadas = request.form.getlist('permissoes')
    escopo_ativos = request.form.get('escopo_ativos', 'setor_responsavel')
    
    if User.query.filter_by(username=username).first():
        flash('Nome de usuário já existe.', 'danger')
        return redirect(url_for('usuarios'))
    
    if User.query.filter_by(email=email).first():
        flash('Email já cadastrado.', 'danger')
        return redirect(url_for('usuarios'))

    password_error = validate_password_policy(password)
    if password_error:
        flash(password_error, 'danger')
        return redirect(url_for('usuarios'))
    
    user = User(username=username, email=email)
    user.set_password(password)
    
    # Adicionar role
    role = None
    if role_id:
        role = db.session.get(Role, int(role_id))
        if role:
            user.roles.append(role)
    
    # Adicionar permissões individuais
    for perm_name in permissoes_selecionadas:
        user.add_permission(perm_name)

    # Escopo de visualização de ativos (todos x setores responsáveis)
    if escopo_ativos == 'todos':
        user.add_permission('visualizar_todos_ativos')
    else:
        user.remove_permission('visualizar_todos_ativos')

    # Super administrador sempre com visão total do sistema.
    if user.has_role('super_admin'):
        user.add_permission('visualizar_todos_ativos')
    
    db.session.add(user)
    db.session.commit()
    flash('Usuário criado com sucesso!', 'success')
    return redirect(url_for('usuarios'))

@app.route('/usuarios/editar/<int:user_id>', methods=['POST'])
@login_required
@permission_required('gerenciar_usuarios')
def editar_usuario(user_id):
    """Rota para editar usuário."""
    user = get_or_404(User, user_id)
    
    username = request.form.get('username')
    email = request.form.get('email')
    role_id = request.form.get('role_id')
    permissoes_selecionadas = request.form.getlist('permissoes')
    escopo_ativos = request.form.get('escopo_ativos', 'setor_responsavel')
    
    # Verificar se username já existe em outro usuário
    existing_user = User.query.filter_by(username=username).first()
    if existing_user and existing_user.id != user.id:
        flash('Nome de usuário já existe.', 'danger')
        return redirect(url_for('usuarios'))
    
    # Verificar se email já existe em outro usuário
    existing_email = User.query.filter_by(email=email).first()
    if existing_email and existing_email.id != user.id:
        flash('Email já cadastrado.', 'danger')
        return redirect(url_for('usuarios'))
    
    user.username = username
    user.email = email
    
    # Atualizar role
    role = None
    if role_id:
        role = db.session.get(Role, int(role_id))
        if role:
            user.roles = [role]
    
    # Atualizar permissões individuais - primeiro remove todas
    user.direct_permissions = []
    # Depois adiciona as selecionadas
    for perm_name in permissoes_selecionadas:
        user.add_permission(perm_name)

    # Escopo de visualização de ativos (todos x setores responsáveis)
    if escopo_ativos == 'todos':
        user.add_permission('visualizar_todos_ativos')
    else:
        user.remove_permission('visualizar_todos_ativos')

    # Super administrador sempre com visão total do sistema.
    if user.has_role('super_admin'):
        user.add_permission('visualizar_todos_ativos')
    
    # Atualizar senha se fornecida
    password = request.form.get('password')
    if password:
        password_error = validate_password_policy(password)
        if password_error:
            flash(password_error, 'danger')
            return redirect(url_for('usuarios'))
        user.set_password(password)
    
    db.session.commit()
    flash('Usuário atualizado com sucesso!', 'success')
    return redirect(url_for('usuarios'))

@app.route('/usuarios/excluir/<int:user_id>', methods=['POST'])
@login_required
@permission_required('gerenciar_usuarios')
def excluir_usuario(user_id):
    """Rota para desativar usuário de forma segura (mantendo histórico)."""
    user = get_or_404(User, user_id)
    
    # Não permitir excluir a si mesmo
    if user.id == current_user.id:
        flash('Você não pode excluir seu próprio usuário.', 'danger')
        return redirect(url_for('usuarios'))

    if not user.ativo:
        if user.excluido:
            flash('Usuário já foi excluído definitivamente.', 'warning')
            return redirect(url_for('usuarios'))
        user.excluido = True
        user.excluido_em = utcnow()
        log = Log(
            usuario_id=current_user.id,
            acao='excluir_usuario',
            tabela='usuarios',
            registro_id=user.id,
            dados_novos=json.dumps({'status': 'excluido_definitivo'}),
            ip=request.remote_addr
        )
        db.session.add(log)
        db.session.commit()
        flash('Usuário excluído definitivamente com sucesso!', 'success')
        return redirect(url_for('usuarios'))

    # Mantém consistência de setores onde ele era responsável.
    Setor.query.filter(Setor.responsavel_id == user.id).update({'responsavel_id': None}, synchronize_session=False)
    db.session.execute(text('DELETE FROM setor_responsaveis WHERE user_id = :user_id'), {'user_id': user.id})

    # Libera username/email para reutilização sem quebrar unicidade.
    username_original = user.username
    email_original = user.email
    sufixo = utcnow().strftime('%Y%m%d%H%M%S')
    user.username = f'desativado_{user.id}_{sufixo}'
    user.email = f'desativado_{user.id}_{sufixo}@local.invalid'
    user.set_password(uuid4().hex)
    user.roles = []
    user.direct_permissions = []
    user.ativo = False
    user.desativado_em = utcnow()
    user.motivo_desativacao = f'Desativado por {current_user.username}'
    user.excluido = False
    user.excluido_em = None

    log = Log(
        usuario_id=current_user.id,
        acao='desativar_usuario',
        tabela='usuarios',
        registro_id=user.id,
        dados_novos=json.dumps({
            'username_original': username_original,
            'email_original': email_original,
            'status': 'desativado'
        }),
        ip=request.remote_addr
    )
    db.session.add(log)
    db.session.commit()
    send_operational_notification(
        'Transferência pendente de confirmação',
        (
            f'Ativo {ativo.numero_patrimonio} - {ativo.nome} enviado para '
            f'{setor_destino.nome}. Responsável destino: '
            f'{", ".join(setor_destino.responsaveis_nomes) if setor_destino.responsaveis_nomes else "não informado"}.'
        ),
        emails=[u.email for u in setor_destino.responsaveis if u.email] or None
    )
    flash('Usuário desativado com sucesso!', 'success')
    return redirect(url_for('usuarios'))

# Novas rotas para gerenciar permissões individuais de usuários
@app.route('/usuarios/<int:user_id>/adicionar-permissao', methods=['POST'])
@login_required
@permission_required('gerenciar_permissoes')
def adicionar_permissao_usuario(user_id):
    """Rota para adicionar uma permissão direta ao usuário."""
    user = get_or_404(User, user_id)
    permission_name = request.form.get('permission_name')
    
    if user.add_permission(permission_name):
        db.session.commit()
        flash(f'Permissão "{permission_name}" adicionada ao usuário {user.username}!', 'success')
    else:
        flash(f'Permissão "{permission_name}" não existe ou já foi adicionada.', 'warning')
    
    return redirect(url_for('usuarios'))

@app.route('/usuarios/<int:user_id>/remover-permissao', methods=['POST'])
@login_required
@permission_required('gerenciar_permissoes')
def remover_permissao_usuario(user_id):
    """Rota para remover uma permissão direta do usuário."""
    user = get_or_404(User, user_id)
    permission_name = request.form.get('permission_name')
    
    if user.remove_permission(permission_name):
        db.session.commit()
        flash(f'Permissão "{permission_name}" removida do usuário {user.username}!', 'success')
    else:
        flash(f'Permissão "{permission_name}" não existe ou não foi atribuída.', 'warning')
    
    return redirect(url_for('usuarios'))

# Rotas para gerenciar permissões do sistema (apenas Super Admin)
@app.route('/permissoes')
@login_required
@role_required('super_admin')
def permissoes():

    """Rota para listar todas as permissões do sistema."""
    permissoes = Permission.query.order_by(Permission.name).all()
    return render_template('permissoes.html', permissoes=permissoes)

@app.route('/perfis')
@login_required
@role_required('super_admin')
def perfis():

    """Rota para listar todos os perfis e suas permissões."""
    roles = Role.query.all()
    permissoes = Permission.query.order_by(Permission.name).all()
    return render_template('perfis.html', roles=roles, permissoes=permissoes)

@app.route('/perfis/criar', methods=['POST'])
@login_required
@role_required('super_admin')
def criar_perfil():

    """Rota para criar novo perfil."""
    nome = request.form.get('nome')
    descricao = request.form.get('descricao')
    
    if Role.query.filter_by(name=nome).first():
        flash('Nome do perfil já existe.', 'danger')
        return redirect(url_for('perfis'))
    
    role = Role(name=nome, description=descricao)
    db.session.add(role)
    db.session.commit()
    
    flash(f'Perfil "{nome}" criado com sucesso!', 'success')
    return redirect(url_for('perfis'))

@app.route('/perfis/<int:role_id>/editar', methods=['POST'])
@login_required
@role_required('super_admin')
def editar_perfil(role_id):
    """Rota para editar perfil."""
    role = get_or_404(Role, role_id)
    
    nome = request.form.get('nome')
    descricao = request.form.get('descricao')
    
    # PROTEÇÃO: Não permitir renomear o super_admin
    if role.name == 'super_admin' and nome != 'super_admin':
        flash('Não é permitido renomear o perfil super_admin.', 'danger')
        return redirect(url_for('perfis'))
    
    # Verificar se nome já existe em outro perfil
    existing = Role.query.filter_by(name=nome).first()
    if existing and existing.id != role.id:
        flash('Nome do perfil já existe.', 'danger')
        return redirect(url_for('perfis'))
    
    role.name = nome
    role.description = descricao
    db.session.commit()
    
    flash(f'Perfil "{nome}" atualizado com sucesso!', 'success')
    return redirect(url_for('perfis'))


@app.route('/perfis/<int:role_id>/excluir', methods=['POST'])
@login_required
@role_required('super_admin')
def excluir_perfil(role_id):
    """Rota para excluir perfil."""
    role = get_or_404(Role, role_id)
    
    # PROTEÇÃO: Não permitir excluir o super_admin
    if role.name == 'super_admin':
        flash('Não é permitido excluir o perfil super_admin.', 'danger')
        return redirect(url_for('perfis'))
    
    # Verificar se há usuários com este perfil
    if role.users:
        flash(f'Não é possível excluir o perfil "{role.name}" pois existem usuários associados.', 'danger')
        return redirect(url_for('perfis'))
    
    db.session.delete(role)
    db.session.commit()
    
    flash(f'Perfil "{role.name}" excluído com sucesso!', 'success')
    return redirect(url_for('perfis'))


@app.route('/perfis/<int:role_id>/permissao/adicionar', methods=['POST'])
@login_required
@role_required('super_admin')
def adicionar_permissao_perfil(role_id):

    """Rota para adicionar permissão a um perfil."""
    role = get_or_404(Role, role_id)
    permission_name = request.form.get('permission_name')
    
    permission = Permission.query.filter_by(name=permission_name).first()
    if permission and permission not in role.permissions:
        role.permissions.append(permission)
        db.session.commit()
        flash(f'Permissão "{permission_name}" adicionada ao perfil "{role.name}"!', 'success')
    else:
        flash(f'Permissão não encontrada ou já existe no perfil.', 'warning')
    
    return redirect(url_for('perfis'))

@app.route('/perfis/<int:role_id>/permissao/remover', methods=['POST'])
@login_required
@role_required('super_admin')
def remover_permissao_perfil(role_id):
    """Rota para remover permissão de um perfil."""
    role = get_or_404(Role, role_id)
    permission_name = request.form.get('permission_name')
    
    # PROTEÇÃO: Não permitir remover permissões críticas do super_admin
    if role.name == 'super_admin' and permission_name in ['gerenciar_permissoes', 'gerenciar_roles']:
        flash(f'Não é permitido remover a permissão "{permission_name}" do perfil super_admin.', 'danger')
        return redirect(url_for('perfis'))
    
    permission = Permission.query.filter_by(name=permission_name).first()
    if permission and permission in role.permissions:
        role.permissions.remove(permission)
        db.session.commit()
        flash(f'Permissão "{permission_name}" removida do perfil "{role.name}"!', 'success')
    else:
        flash(f'Permissão não encontrada ou não existe no perfil.', 'warning')
    
    return redirect(url_for('perfis'))


# Rotas de Histórico de Auditoria
@app.route('/historico-usuarios')
@login_required
@permission_required('acessar_historico_usuarios')
@permission_required('gerenciar_usuarios')
def historico_usuarios():
    """Rota para exibir histórico completo de todos os usuários (apenas Super Admin).
    Este histórico é permanente e não pode ser excluído ou alterado.
    """
    from datetime import datetime, timedelta
    
    # Obter filtros da URL
    usuario_id = request.args.get('usuario_id', type=int)
    acao_filter = request.args.get('acao', '')
    tabela_filter = request.args.get('tabela', '')
    data_inicio = request.args.get('data_inicio', '')
    data_fim = request.args.get('data_fim', '')
    
    # Query base
    query = Log.query
    
    # Aplicar filtros
    if usuario_id:
        query = query.filter(Log.usuario_id == usuario_id)
    
    if acao_filter:
        query = query.filter(Log.acao == acao_filter)
    
    if tabela_filter:
        query = query.filter(Log.tabela == tabela_filter)
    
    if data_inicio:
        try:
            data_inicio_dt = datetime.strptime(data_inicio, '%Y-%m-%d')
            query = query.filter(Log.data_hora >= data_inicio_dt)
        except:
            pass
    
    if data_fim:
        try:
            data_fim_dt = datetime.strptime(data_fim, '%Y-%m-%d')
            # Incluir todo o dia final
            data_fim_dt = data_fim_dt + timedelta(days=1)
            query = query.filter(Log.data_hora < data_fim_dt)
        except:
            pass
    
    # Ordenar por data mais recente
    logs = query.order_by(Log.data_hora.desc()).all()
    
    # Obter dados para os filtros dropdown
    usuarios = User.query.order_by(User.username).all()
    
    # Contagens para estatísticas
    total_registros = len(logs)
    total_usuarios_ativos = db.session.query(Log.usuario_id).distinct().count()
    
    # Ações distintas
    acoes_disponiveis = db.session.query(Log.acao).distinct().all()
    acoes_disponiveis = [a[0] for a in acoes_disponiveis]
    
    # Tabelas distintas
    tabelas_disponiveis = db.session.query(Log.tabela).distinct().all()
    tabelas_disponiveis = [t[0] for t in tabelas_disponiveis]
    
    return render_template('historico_usuarios.html',
                          logs=logs,
                          usuarios=usuarios,
                          acoes_disponiveis=acoes_disponiveis,
                          tabelas_disponiveis=tabelas_disponiveis,
                          usuario_id_selecionado=usuario_id,
                          acao_selecionada=acao_filter,
                          tabela_selecionada=tabela_filter,
                          data_inicio=data_inicio,
                          data_fim=data_fim,
                          total_registros=total_registros,
                          total_usuarios_ativos=total_usuarios_ativos)


# Rotas de Gerenciamento de Setores
@app.route('/setores')
@login_required
@permission_required('acessar_setores')
@permission_required('gerenciar_setores')
def setores():
    """Rota para listar setores."""
    setores = Setor.query.order_by(Setor.nome).all()
    usuarios = User.query.filter(
        User.excluido == False,
        User.ativo == True
    ).order_by(User.username).all()
    
    # Histórico recente (últimos 10 logs)
    historico_recente = Log.query.order_by(Log.data_hora.desc()).limit(10).all()
    
    return render_template('setores.html', setores=setores, usuarios=usuarios, historico_recente=historico_recente)

@app.route('/setores/criar', methods=['POST'])
@login_required
@permission_required('gerenciar_setores')
def criar_setor():
    """Rota para criar novo setor."""
    nome = (request.form.get('nome') or '').strip()
    descricao = (request.form.get('descricao') or '').strip()
    responsavel_ids_raw = request.form.getlist('responsavel_ids')
    if not responsavel_ids_raw:
        responsavel_id = request.form.get('responsavel_id')
        responsavel_ids_raw = [responsavel_id] if responsavel_id else []
    
    # Verificar se nome já existe
    if Setor.query.filter_by(nome=nome).first():
        flash('Nome do setor já existe.', 'danger')
        return redirect(url_for('setores'))

    responsaveis = []
    if responsavel_ids_raw:
        responsavel_ids = []
        for rid in responsavel_ids_raw:
            try:
                responsavel_ids.append(int(rid))
            except (TypeError, ValueError):
                flash('Responsável informado é inválido.', 'danger')
                return redirect(url_for('setores'))
        responsaveis = User.query.filter(
            User.id.in_(responsavel_ids),
            User.excluido == False,
            User.ativo == True
        ).all()
        if len(responsaveis) != len(set(responsavel_ids)):
            flash('Um ou mais responsáveis informados são inválidos, excluídos ou desativados.', 'danger')
            return redirect(url_for('setores'))
        responsaveis.sort(key=lambda u: u.username.lower())
    
    setor = Setor(
        nome=nome,
        descricao=descricao,
        responsavel_id=responsaveis[0].id if responsaveis else None
    )
    setor.responsaveis = responsaveis
    db.session.add(setor)
    db.session.commit()
    
    # Criar log de auditoria
    log = Log(
        usuario_id=current_user.id,
        acao='criar',
        tabela='setores',
        registro_id=setor.id,
        dados_novos=json.dumps({
            'nome': nome,
            'descricao': descricao,
            'responsaveis': [u.username for u in responsaveis]
        })
    )
    db.session.add(log)
    db.session.commit()
    
    flash('Setor criado com sucesso!', 'success')
    return redirect(url_for('setores'))

@app.route('/setores/editar/<int:setor_id>', methods=['POST'])
@login_required
@permission_required('gerenciar_setores')
def editar_setor(setor_id):
    """Rota para editar setor."""
    setor = get_or_404(Setor, setor_id)
    
    nome = (request.form.get('nome') or '').strip()
    descricao = (request.form.get('descricao') or '').strip()
    responsavel_ids_raw = request.form.getlist('responsavel_ids')
    if not responsavel_ids_raw:
        responsavel_id = request.form.get('responsavel_id')
        responsavel_ids_raw = [responsavel_id] if responsavel_id else []
    
    # Verificar se nome já existe em outro setor
    existing_setor = Setor.query.filter_by(nome=nome).first()
    if existing_setor and existing_setor.id != setor.id:
        flash('Nome do setor já existe.', 'danger')
        return redirect(url_for('setores'))
    
    # Salvar dados anteriores para log
    dados_anteriores = json.dumps({
        'nome': setor.nome,
        'descricao': setor.descricao,
        'responsaveis': setor.responsaveis_nomes
    })

    responsaveis = []
    if responsavel_ids_raw:
        responsavel_ids = []
        for rid in responsavel_ids_raw:
            try:
                responsavel_ids.append(int(rid))
            except (TypeError, ValueError):
                flash('Responsável informado é inválido.', 'danger')
                return redirect(url_for('setores'))
        responsaveis = User.query.filter(
            User.id.in_(responsavel_ids),
            User.excluido == False,
            User.ativo == True
        ).all()
        if len(responsaveis) != len(set(responsavel_ids)):
            flash('Um ou mais responsáveis informados são inválidos, excluídos ou desativados.', 'danger')
            return redirect(url_for('setores'))
        responsaveis.sort(key=lambda u: u.username.lower())
    
    setor.nome = nome
    setor.descricao = descricao
    setor.responsavel_id = responsaveis[0].id if responsaveis else None
    setor.responsaveis = responsaveis
    
    db.session.commit()
    
    # Criar log de auditoria
    log = Log(
        usuario_id=current_user.id,
        acao='editar',
        tabela='setores',
        registro_id=setor.id,
        dados_anteriores=dados_anteriores,
        dados_novos=json.dumps({
            'nome': nome,
            'descricao': descricao,
            'responsaveis': [u.username for u in responsaveis]
        })
    )
    db.session.add(log)
    db.session.commit()
    
    flash('Setor atualizado com sucesso!', 'success')
    return redirect(url_for('setores'))

@app.route('/setores/excluir/<int:setor_id>', methods=['POST'])
@login_required
@permission_required('gerenciar_setores')
def excluir_setor(setor_id):
    """Rota para excluir setor."""
    setor = get_or_404(Setor, setor_id)
    
    # Salvar dados para log antes de excluir
    dados_anteriores = json.dumps({'nome': setor.nome, 'descricao': setor.descricao})
    
    db.session.delete(setor)
    db.session.commit()
    
    # Criar log de auditoria
    log = Log(
        usuario_id=current_user.id,
        acao='excluir',
        tabela='setores',
        registro_id=setor_id,
        dados_anteriores=dados_anteriores
    )
    db.session.add(log)
    db.session.commit()
    
    flash('Setor excluído com sucesso!', 'success')
    return redirect(url_for('setores'))

# Rotas de Gerenciamento de Ativos
@app.route('/ativos')
@login_required
@permission_required('acessar_ativos')
def ativos():
    """Rota para listar ativos."""
    busca = request.args.get('busca', '')
    status_filter = request.args.get('status', '')
    categoria_filter = request.args.get('categoria', '')
    setor_filter = request.args.get('setor', '')
    data_inicio = request.args.get('data_inicio', '')
    data_fim = request.args.get('data_fim', '')
    mostrar_excluidos = request.args.get('excluidos', 'false') == 'true'
    export_format = request.args.get('export', '')
    
    query = _apply_ativo_scope(Ativo.query)
    
    if not mostrar_excluidos:
        query = query.filter(Ativo.excluido == False)
    
    if busca:
        query = query.filter(
            (Ativo.numero_patrimonio.contains(busca)) | 
            (Ativo.nome.contains(busca))
        )
    
    if status_filter:
        query = query.filter(Ativo.status == status_filter)
    
    if categoria_filter:
        query = query.filter(Ativo.categoria_id == int(categoria_filter))
    
    if setor_filter:
        query = query.filter(Ativo.setor_id == int(setor_filter))

    if data_inicio:
        try:
            query = query.filter(Ativo.created_at >= datetime.strptime(data_inicio, '%Y-%m-%d'))
        except ValueError:
            flash('Data inicial inválida.', 'warning')
    if data_fim:
        try:
            fim = datetime.strptime(data_fim, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(Ativo.created_at < fim)
        except ValueError:
            flash('Data final inválida.', 'warning')
    
    ativos_list = query.order_by(Ativo.numero_patrimonio).all()

    if export_format == 'csv':
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['Patrimonio', 'Nome', 'Marca', 'Modelo', 'Status', 'Categoria', 'Setor', 'Criado em'])
        for item in ativos_list:
            writer.writerow([
                item.numero_patrimonio,
                item.nome,
                item.marca or '',
                item.modelo or '',
                item.status,
                item.categoria.nome if item.categoria else '',
                item.setor.nome if item.setor else '',
                item.created_at.strftime('%Y-%m-%d %H:%M:%S') if item.created_at else ''
            ])
        return Response(
            output.getvalue(),
            mimetype='text/csv',
            headers={'Content-Disposition': 'attachment; filename=ativos.csv'}
        )

    categorias = Categoria.query.filter_by(ativa=True).all()
    setores_query = Setor.query.order_by(Setor.nome)
    if not _is_global_asset_viewer():
        setor_ids = _responsavel_setor_ids()
        if setor_ids:
            setores_query = setores_query.filter(Setor.id.in_(setor_ids))
    setores = setores_query.all()
    
    # Histórico recente (últimos 10 logs)
    historico_recente = Log.query.order_by(Log.data_hora.desc()).limit(10).all()
    
    return render_template('ativos.html', 
                          ativos=ativos_list, 
                          categorias=categorias, 
                          setores=setores,
                          busca=busca,
                          status_filter=status_filter,
                          categoria_filter=categoria_filter,
                          setor_filter=setor_filter,
                          data_inicio=data_inicio,
                          data_fim=data_fim,
                          mostrar_excluidos=mostrar_excluidos,
                          historico_recente=historico_recente)

@app.route('/ativos/criar', methods=['GET', 'POST'])
@login_required
@permission_required('criar_ativo')
def criar_ativo():
    """Rota para criar novo ativo."""
    if request.method == 'POST':
        numero_patrimonio = (request.form.get('numero_patrimonio') or '').strip()
        nome = request.form.get('nome')
        marca = request.form.get('marca')
        modelo = request.form.get('modelo')
        categoria_id = request.form.get('categoria_id')
        setor_id = request.form.get('setor_id')
        status = request.form.get('status', 'ativo')
        observacoes = request.form.get('observacoes')
        fornecedor = request.form.get('fornecedor')
        nota_fiscal = request.form.get('nota_fiscal')
        valor_compra = parse_optional_decimal(request.form.get('valor_compra'))
        data_compra = parse_optional_date(request.form.get('data_compra'))
        garantia_ate = parse_optional_date(request.form.get('garantia_ate'))
        vida_util_meses = parse_optional_int(request.form.get('vida_util_meses'))
        
        if not numero_patrimonio:
            numero_patrimonio = generate_numero_patrimonio()

        # Verificar se número de patrimônio já existe
        if Ativo.query.filter_by(numero_patrimonio=numero_patrimonio).first():
            flash('Número de patrimônio já existe.', 'danger')
            return redirect(url_for('criar_ativo'))
        
        # Validar 4 imagens obrigatórias
        imagens = []
        for i in range(1, 5):
            img_file = request.files.get(f'imagem_{i}')
            if not img_file or img_file.filename == '':
                flash(f'Imagem {i} é obrigatória.', 'danger')
                return redirect(url_for('criar_ativo'))
            imagens.append(img_file)
        
        # Criar ativo
        ativo = Ativo(
            numero_patrimonio=numero_patrimonio,
            nome=nome,
            marca=marca,
            modelo=modelo,
            categoria_id=categoria_id if categoria_id else None,
            setor_id=setor_id if setor_id else None,
            status=status,
            observacoes=observacoes,
            fornecedor=fornecedor,
            nota_fiscal=nota_fiscal,
            valor_compra=valor_compra,
            data_compra=data_compra,
            garantia_ate=garantia_ate,
            vida_util_meses=vida_util_meses
        )
        db.session.add(ativo)
        db.session.flush()  # Para obter o ID
        
        # Salvar imagens
        for i, img_file in enumerate(imagens, 1):
            try:
                image_path = save_uploaded_image(img_file, f'ativo_{ativo.id}_{i}')
                ativo_imagem = AtivoImagem(
                    ativo_id=ativo.id,
                    imagem_path=image_path,
                    ordem=i
                )
                db.session.add(ativo_imagem)
            except ValueError as exc:
                db.session.rollback()
                flash(f'Erro na imagem {i}: {exc}', 'danger')
                return redirect(url_for('criar_ativo'))
        
        # Criar histórico
        historico = AtivoHistorico(
            ativo_id=ativo.id,
            acao='criar',
            usuario_id=current_user.id,
            dados_novos=json.dumps({
                'numero_patrimonio': numero_patrimonio,
                'nome': nome,
                'marca': marca,
                'modelo': modelo,
                'status': status,
                'fornecedor': fornecedor,
                'nota_fiscal': nota_fiscal,
                'valor_compra': valor_compra,
                'data_compra': data_compra.isoformat() if data_compra else None,
                'garantia_ate': garantia_ate.isoformat() if garantia_ate else None,
                'vida_util_meses': vida_util_meses
            })
        )
        db.session.add(historico)
        
        # Criar log de auditoria
        log = Log(
            usuario_id=current_user.id,
            acao='criar',
            tabela='ativos',
            registro_id=ativo.id,
            dados_novos=json.dumps({'numero_patrimonio': numero_patrimonio, 'nome': nome})
        )
        db.session.add(log)
        
        db.session.commit()
        flash('Ativo criado com sucesso!', 'success')
        return redirect(url_for('ativos'))
    
    categorias = Categoria.query.filter_by(ativa=True).all()
    setores = Setor.query.order_by(Setor.nome).all()
    return render_template('ativos_form.html', ativo=None, categorias=categorias, setores=setores)

@app.route('/ativos/editar/<int:ativo_id>', methods=['GET', 'POST'])
@login_required
@permission_required('editar_ativo')
def editar_ativo(ativo_id):
    """Rota para editar ativo."""
    ativo = get_or_404(Ativo, ativo_id)
    
    if request.method == 'POST':
        # Salvar dados anteriores
        dados_anteriores = json.dumps({
            'numero_patrimonio': ativo.numero_patrimonio,
            'nome': ativo.nome,
            'marca': ativo.marca,
            'modelo': ativo.modelo,
            'categoria_id': ativo.categoria_id,
            'setor_id': ativo.setor_id,
            'status': ativo.status,
            'observacoes': ativo.observacoes,
            'fornecedor': ativo.fornecedor,
            'nota_fiscal': ativo.nota_fiscal,
            'valor_compra': float(ativo.valor_compra) if ativo.valor_compra is not None else None,
            'data_compra': ativo.data_compra.isoformat() if ativo.data_compra else None,
            'garantia_ate': ativo.garantia_ate.isoformat() if ativo.garantia_ate else None,
            'vida_util_meses': ativo.vida_util_meses
        })
        
        novo_numero = (request.form.get('numero_patrimonio') or '').strip()
        existing = Ativo.query.filter_by(numero_patrimonio=novo_numero).first()
        if existing and existing.id != ativo.id:
            flash('Número de patrimônio já existe.', 'danger')
            return redirect(url_for('editar_ativo', ativo_id=ativo.id))

        ativo.numero_patrimonio = novo_numero
        ativo.nome = request.form.get('nome')
        ativo.marca = request.form.get('marca')
        ativo.modelo = request.form.get('modelo')
        ativo.categoria_id = request.form.get('categoria_id') if request.form.get('categoria_id') else None
        ativo.setor_id = request.form.get('setor_id') if request.form.get('setor_id') else None
        ativo.status = request.form.get('status')
        ativo.observacoes = request.form.get('observacoes')
        ativo.fornecedor = request.form.get('fornecedor')
        ativo.nota_fiscal = request.form.get('nota_fiscal')
        ativo.valor_compra = parse_optional_decimal(request.form.get('valor_compra'))
        ativo.data_compra = parse_optional_date(request.form.get('data_compra'))
        ativo.garantia_ate = parse_optional_date(request.form.get('garantia_ate'))
        ativo.vida_util_meses = parse_optional_int(request.form.get('vida_util_meses'))

        imagens_atualizadas = []
        for i in range(1, 5):
            img_file = request.files.get(f'imagem_{i}')
            if not img_file or not img_file.filename:
                continue
            try:
                image_path = save_uploaded_image(img_file, f'ativo_{ativo.id}_{i}_upd')
            except ValueError as exc:
                flash(f'Erro na imagem {i}: {exc}', 'danger')
                return redirect(url_for('editar_ativo', ativo_id=ativo.id))

            imagem_existente = AtivoImagem.query.filter_by(ativo_id=ativo.id, ordem=i).first()
            if imagem_existente:
                imagem_existente.imagem_path = image_path
            else:
                db.session.add(AtivoImagem(ativo_id=ativo.id, imagem_path=image_path, ordem=i))
            imagens_atualizadas.append(i)
        
        # Criar histórico
        historico = AtivoHistorico(
            ativo_id=ativo.id,
            acao='editar',
            usuario_id=current_user.id,
            dados_anteriores=dados_anteriores,
            dados_novos=json.dumps({
                'numero_patrimonio': ativo.numero_patrimonio,
                'nome': ativo.nome,
                'marca': ativo.marca,
                'modelo': ativo.modelo,
                'status': ativo.status,
                'fornecedor': ativo.fornecedor,
                'nota_fiscal': ativo.nota_fiscal,
                'valor_compra': float(ativo.valor_compra) if ativo.valor_compra is not None else None,
                'data_compra': ativo.data_compra.isoformat() if ativo.data_compra else None,
                'garantia_ate': ativo.garantia_ate.isoformat() if ativo.garantia_ate else None,
                'vida_util_meses': ativo.vida_util_meses,
                'imagens_atualizadas': imagens_atualizadas
            })
        )
        db.session.add(historico)
        
        # Criar log de auditoria
        log = Log(
            usuario_id=current_user.id,
            acao='editar',
            tabela='ativos',
            registro_id=ativo.id,
            dados_anteriores=dados_anteriores,
            dados_novos=json.dumps({
                'numero_patrimonio': ativo.numero_patrimonio,
                'nome': ativo.nome,
                'imagens_atualizadas': imagens_atualizadas
            })
        )
        db.session.add(log)
        
        db.session.commit()
        flash('Ativo atualizado com sucesso!', 'success')
        return redirect(url_for('ativos'))
    
    categorias = Categoria.query.filter_by(ativa=True).all()
    setores = Setor.query.order_by(Setor.nome).all()
    return render_template('ativos_form.html', ativo=ativo, categorias=categorias, setores=setores)

@app.route('/ativos/excluir/<int:ativo_id>', methods=['POST'])
@login_required
@permission_required('excluir_ativo')
def excluir_ativo(ativo_id):
    """Rota para excluir ativo (soft delete)."""
    ativo = get_or_404(Ativo, ativo_id)
    
    # Salvar dados para log
    dados_anteriores = json.dumps({
        'numero_patrimonio': ativo.numero_patrimonio,
        'nome': ativo.nome,
        'status': ativo.status
    })
    
    # Soft delete
    ativo.excluido = True
    from datetime import datetime
    ativo.data_exclusao = utcnow()
    
    db.session.commit()
    
    # Criar histórico
    historico = AtivoHistorico(
        ativo_id=ativo.id,
        acao='excluir',
        usuario_id=current_user.id,
        dados_anteriores=dados_anteriores
    )
    db.session.add(historico)
    
    # Criar log de auditoria
    log = Log(
        usuario_id=current_user.id,
        acao='excluir',
        tabela='ativos',
        registro_id=ativo.id,
        dados_anteriores=dados_anteriores
    )
    db.session.add(log)
    
    db.session.commit()
    flash('Ativo excluído com sucesso!', 'success')
    return redirect(url_for('ativos'))


def _solicitar_transferencia(ativo, setor_destino_id, assinatura_origem, motivo, foto_origem_path=None):
    """Regra comum de solicitação de transferência."""
    if not setor_destino_id:
        raise ValueError('Setor de destino é obrigatório.')
    if not assinatura_origem:
        raise ValueError('Assinatura da origem é obrigatória.')
    if ativo.status == 'pendente_transferencia':
        raise ValueError('Este ativo já possui uma transferência pendente.')

    setor_destino = get_or_404(Setor, int(setor_destino_id))
    if not setor_destino.responsavel_ids:
        raise ValueError('Defina um responsável no setor de destino antes de transferir.')

    setor_origem = ativo.setor
    setor_origem_id = setor_origem.id if setor_origem else None
    if setor_origem_id == setor_destino.id:
        raise ValueError('Setor de origem e destino não podem ser iguais.')

    dados_anteriores = json.dumps({
        'setor_origem': setor_origem.nome if setor_origem else None,
        'status': ativo.status
    })

    ativo.status = 'pendente_transferencia'

    transferencia = AtivoTransferencia(
        ativo_id=ativo.id,
        setor_origem_id=setor_origem_id,
        setor_destino_id=setor_destino.id,
        assinatura_origem=assinatura_origem,
        assinatura_destino='PENDENTE',
        motivo=motivo,
        foto_origem_path=foto_origem_path,
        status='solicitada',
        usuario_id=current_user.id
    )
    db.session.add(transferencia)

    historico = AtivoHistorico(
        ativo_id=ativo.id,
        acao='solicitar_transferencia',
        usuario_id=current_user.id,
        dados_anteriores=dados_anteriores,
        dados_novos=json.dumps({
            'setor_destino': setor_destino.nome,
            'assinatura_origem': assinatura_origem,
            'responsavel_destino': ', '.join(setor_destino.responsaveis_nomes) if setor_destino.responsaveis_nomes else None,
            'motivo': motivo,
            'foto_origem_path': foto_origem_path
        })
    )
    db.session.add(historico)

    log = Log(
        usuario_id=current_user.id,
        acao='transferir',
        tabela='ativos',
        registro_id=ativo.id,
        dados_anteriores=dados_anteriores,
        dados_novos=json.dumps({
            'setor_destino': setor_destino.nome,
            'status_transferencia': 'solicitada',
            'foto_origem_path': foto_origem_path
        }),
        ip=request.remote_addr
    )
    db.session.add(log)
    db.session.commit()


@app.route('/transferencias')
@login_required
@permission_required('acessar_transferencias')
def transferencias():
    """Aba central de transferências: solicitar e decidir pendências."""
    can_solicitar_transferencia = _can_request_transfer()
    query = _transferencias_pendentes_query_for_user()
    pendencias = query.order_by(AtivoTransferencia.created_at.desc()).all()

    ativos_query = Ativo.query.filter(Ativo.excluido == False, Ativo.status == 'ativo')
    ativos_disponiveis = _apply_ativo_scope(ativos_query).order_by(Ativo.numero_patrimonio).all()
    setores = Setor.query.order_by(Setor.nome).all()

    status_hist = (request.args.get('status_hist') or '').strip()
    busca_hist = (request.args.get('busca_hist') or '').strip()
    historico_query = AtivoTransferencia.query.filter(AtivoTransferencia.status.in_(['aceita', 'rejeitada']))
    if not _is_global_asset_viewer():
        historico_query = historico_query.join(Setor, AtivoTransferencia.setor_destino_id == Setor.id).filter(
            or_(Setor.responsavel_id == current_user.id, Setor.responsaveis.any(User.id == current_user.id))
        )
    if status_hist in ['aceita', 'rejeitada']:
        historico_query = historico_query.filter(AtivoTransferencia.status == status_hist)
    if busca_hist:
        historico_query = historico_query.join(Ativo, AtivoTransferencia.ativo_id == Ativo.id).filter(
            (Ativo.numero_patrimonio.contains(busca_hist)) |
            (Ativo.nome.contains(busca_hist))
        )
    historico_transferencias = historico_query.order_by(AtivoTransferencia.aprovado_em.desc(), AtivoTransferencia.created_at.desc()).limit(300).all()

    return render_template(
        'transferencias.html',
        pendencias=pendencias,
        ativos=ativos_disponiveis,
        setores=setores,
        can_solicitar_transferencia=can_solicitar_transferencia,
        historico_transferencias=historico_transferencias,
        status_hist=status_hist,
        busca_hist=busca_hist
    )


@app.route('/transferencias/solicitar', methods=['POST'])
@login_required
def solicitar_transferencia():
    if not _can_request_transfer():
        abort(403)
    ativo_id = request.form.get('ativo_id')
    setor_destino_id = request.form.get('setor_destino_id')
    assinatura_origem = (request.form.get('assinatura_origem') or '').strip()
    motivo = (request.form.get('motivo') or '').strip()
    foto_origem_file = request.files.get('foto_origem')
    if not ativo_id:
        flash('Ativo é obrigatório.', 'danger')
        return redirect(url_for('transferencias'))
    ativo = get_or_404(Ativo, int(ativo_id))
    if not _can_view_ativo(ativo):
        abort(403)
    foto_origem_path = None
    if foto_origem_file and foto_origem_file.filename:
        try:
            foto_origem_path = save_uploaded_image(foto_origem_file, f'trf_{ativo.id}_{uuid4().hex[:8]}')
        except ValueError as exc:
            flash(f'Erro na foto da transferência: {exc}', 'danger')
            return redirect(url_for('transferencias'))
    try:
        _solicitar_transferencia(ativo, setor_destino_id, assinatura_origem, motivo, foto_origem_path=foto_origem_path)
        flash('Transferência realizada. Aguarde confirmação do responsável do setor destino.', 'success')
    except ValueError as exc:
        flash(str(exc), 'danger')
    return redirect(url_for('transferencias'))


@app.route('/ativos/<int:ativo_id>/transferir', methods=['POST'])
@login_required
def transferir_ativo(ativo_id):
    """Compatibilidade: mantém solicitação a partir da tela de detalhes."""
    if not _can_request_transfer():
        abort(403)
    ativo = get_or_404(Ativo, ativo_id)
    if not _can_view_ativo(ativo):
        abort(403)
    setor_destino_id = request.form.get('setor_destino_id')
    assinatura_origem = (request.form.get('assinatura_origem') or '').strip()
    motivo = (request.form.get('motivo') or '').strip()
    foto_origem_file = request.files.get('foto_origem')
    foto_origem_path = None
    if foto_origem_file and foto_origem_file.filename:
        try:
            foto_origem_path = save_uploaded_image(foto_origem_file, f'trf_{ativo.id}_{uuid4().hex[:8]}')
        except ValueError as exc:
            flash(f'Erro na foto da transferência: {exc}', 'danger')
            return redirect(url_for('ativo_detalhes', ativo_id=ativo.id))
    try:
        _solicitar_transferencia(ativo, setor_destino_id, assinatura_origem, motivo, foto_origem_path=foto_origem_path)
        flash('Transferência realizada. Aguarde confirmação do responsável do setor destino.', 'success')
    except ValueError as exc:
        flash(str(exc), 'danger')
    return redirect(url_for('ativo_detalhes', ativo_id=ativo.id))


@app.route('/transferencias/pendentes')
@login_required
def transferencias_pendentes():
    return redirect(url_for('transferencias'))


@app.route('/transferencias/<int:transferencia_id>/aprovar', methods=['POST'])
@login_required
def aprovar_transferencia(transferencia_id):
    transferencia = get_or_404(AtivoTransferencia, transferencia_id)
    if not _can_approve_transfer(transferencia):
        abort(403)
    if transferencia.status != 'solicitada':
        flash('Transferência já processada.', 'warning')
        return redirect(url_for('transferencias'))

    assinatura_destino = (request.form.get('assinatura_destino') or '').strip()
    if not assinatura_destino:
        flash('Assinatura de recebimento é obrigatória para aprovar.', 'danger')
        return redirect(url_for('transferencias'))

    ativo = transferencia.ativo
    if ativo:
        ativo.setor_id = transferencia.setor_destino_id
        ativo.status = 'transferido'

    transferencia.status = 'aceita'
    transferencia.assinatura_destino = assinatura_destino
    transferencia.aprovado_por_id = current_user.id
    transferencia.aprovado_em = utcnow()
    transferencia.rejeicao_motivo = None

    historico = AtivoHistorico(
        ativo_id=transferencia.ativo_id,
        acao='transferencia_aceita',
        usuario_id=current_user.id,
        dados_novos=json.dumps({
            'setor_destino': transferencia.setor_destino.nome if transferencia.setor_destino else None,
            'assinatura_destino': assinatura_destino
        })
    )
    db.session.add(historico)

    log = Log(
        usuario_id=current_user.id,
        acao='aprovar_transferencia',
        tabela='ativo_transferencia',
        registro_id=transferencia.id,
        dados_novos=json.dumps({'status': 'aceita'}),
        ip=request.remote_addr
    )
    db.session.add(log)
    db.session.commit()
    flash('Transferência aprovada e recebimento confirmado.', 'success')
    return redirect(url_for('transferencias'))


@app.route('/transferencias/<int:transferencia_id>/rejeitar', methods=['POST'])
@login_required
def rejeitar_transferencia(transferencia_id):
    transferencia = get_or_404(AtivoTransferencia, transferencia_id)
    if not _can_approve_transfer(transferencia):
        abort(403)
    if transferencia.status != 'solicitada':
        flash('Transferência já processada.', 'warning')
        return redirect(url_for('transferencias'))

    motivo_rejeicao = (request.form.get('motivo_rejeicao') or '').strip()
    if not motivo_rejeicao:
        flash('Motivo da rejeição é obrigatório.', 'danger')
        return redirect(url_for('transferencias'))

    ativo = transferencia.ativo
    if ativo and ativo.status == 'pendente_transferencia':
        ativo.status = 'ativo'

    transferencia.status = 'rejeitada'
    transferencia.aprovado_por_id = current_user.id
    transferencia.aprovado_em = utcnow()
    transferencia.rejeicao_motivo = motivo_rejeicao

    historico = AtivoHistorico(
        ativo_id=transferencia.ativo_id,
        acao='transferencia_rejeitada',
        usuario_id=current_user.id,
        dados_novos=json.dumps({
            'setor_destino': transferencia.setor_destino.nome if transferencia.setor_destino else None,
            'motivo_rejeicao': motivo_rejeicao
        })
    )
    db.session.add(historico)

    log = Log(
        usuario_id=current_user.id,
        acao='rejeitar_transferencia',
        tabela='ativo_transferencia',
        registro_id=transferencia.id,
        dados_novos=json.dumps({'status': 'rejeitada', 'motivo_rejeicao': motivo_rejeicao}),
        ip=request.remote_addr
    )
    db.session.add(log)
    db.session.commit()
    flash('Transferência rejeitada.', 'info')
    return redirect(url_for('transferencias'))


@app.route('/ativos/<int:ativo_id>/baixar', methods=['POST'])
@login_required
@permission_required('baixar_ativo')
def baixar_ativo(ativo_id):
    """Baixa patrimonial com motivo obrigatório e histórico imutável."""
    ativo = get_or_404(Ativo, ativo_id)
    motivo = (request.form.get('motivo_baixa') or '').strip()
    assinatura = (request.form.get('assinatura_baixa') or '').strip()
    if not motivo:
        flash('Motivo da baixa é obrigatório.', 'danger')
        return redirect(url_for('ativo_detalhes', ativo_id=ativo.id))
    if not assinatura:
        flash('Assinatura de baixa é obrigatória.', 'danger')
        return redirect(url_for('ativo_detalhes', ativo_id=ativo.id))

    dados_anteriores = json.dumps({'status': ativo.status, 'setor_id': ativo.setor_id})
    ativo.status = 'baixado'

    historico = AtivoHistorico(
        ativo_id=ativo.id,
        acao='baixa',
        usuario_id=current_user.id,
        dados_anteriores=dados_anteriores,
        dados_novos=json.dumps({'motivo': motivo, 'assinatura': assinatura, 'status': 'baixado'})
    )
    db.session.add(historico)

    log = Log(
        usuario_id=current_user.id,
        acao='baixa',
        tabela='ativos',
        registro_id=ativo.id,
        dados_anteriores=dados_anteriores,
        dados_novos=json.dumps({'motivo': motivo, 'status': 'baixado'}),
        ip=request.remote_addr
    )
    db.session.add(log)
    db.session.commit()
    flash('Ativo baixado com sucesso.', 'success')
    return redirect(url_for('ativo_detalhes', ativo_id=ativo.id))

@app.route('/ativos/<int:ativo_id>')
@login_required
def ativo_detalhes(ativo_id):
    """Rota para ver detalhes de um ativo."""
    ativo = get_or_404(Ativo, ativo_id)
    if not _can_view_ativo(ativo):
        abort(403)
    setores = Setor.query.order_by(Setor.nome).all()
    tipo_evento = (request.args.get('tipo_evento') or 'todos').strip().lower()
    if tipo_evento not in ['todos', 'ativo', 'os', 'transferencia']:
        tipo_evento = 'todos'
    periodo = (request.args.get('periodo') or '30').strip().lower()
    if periodo not in ['7', '30', '90', 'all']:
        periodo = '30'
    timeline_eventos = _build_ativo_timeline(ativo, tipo_evento=tipo_evento, periodo=periodo)
    return render_template(
        'ativos_detalhes.html',
        ativo=ativo,
        setores=setores,
        can_solicitar_transferencia=_can_request_transfer(),
        timeline_eventos=timeline_eventos,
        timeline_tipo_evento=tipo_evento,
        timeline_periodo=periodo
    )

# Rotas de Gerenciamento de Ordens de Serviço
@app.route('/ordens-servico')
@login_required
@permission_required('acessar_ordens_servico')
def ordens_servico():
    """Rota para listar ordens de serviço."""
    busca = request.args.get('busca', '')
    status_filter = request.args.get('status', '')
    prioridade_filter = request.args.get('prioridade', '')
    tecnico_filter = request.args.get('tecnico', '')
    data_inicio = request.args.get('data_inicio', '')
    data_fim = request.args.get('data_fim', '')
    export_format = request.args.get('export', '')
    
    query = _apply_os_scope(OrdemServico.query)
    
    if busca:
        query = query.filter(
            (OrdemServico.numero_os.contains(busca)) | 
            (OrdemServico.descricao_problema.contains(busca))
        )
    
    if status_filter:
        if status_filter == 'pendentes':
            query = query.filter(OrdemServico.status.in_(['aberta', 'em_andamento', 'aguardando_peca']))
        else:
            query = query.filter(OrdemServico.status == status_filter)
    
    if prioridade_filter:
        query = query.filter(OrdemServico.prioridade == prioridade_filter)

    if tecnico_filter:
        query = query.filter(OrdemServico.tecnico_id == int(tecnico_filter))

    if data_inicio:
        try:
            query = query.filter(OrdemServico.data_abertura >= datetime.strptime(data_inicio, '%Y-%m-%d'))
        except ValueError:
            flash('Data inicial inválida.', 'warning')
    if data_fim:
        try:
            fim = datetime.strptime(data_fim, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(OrdemServico.data_abertura < fim)
        except ValueError:
            flash('Data final inválida.', 'warning')
    
    ordens = query.order_by(OrdemServico.data_abertura.desc()).all()

    if export_format == 'csv':
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['Numero', 'Ativo', 'Status', 'Prioridade', 'Tecnico', 'Atrasada', 'Abertura', 'Fechamento'])
        for os_item in ordens:
            writer.writerow([
                os_item.numero_os,
                os_item.ativo.nome if os_item.ativo else '',
                os_item.status,
                os_item.prioridade,
                os_item.tecnico.username if os_item.tecnico else '',
                'sim' if os_item.atrasada else 'nao',
                os_item.data_abertura.strftime('%Y-%m-%d %H:%M:%S') if os_item.data_abertura else '',
                os_item.data_fechamento.strftime('%Y-%m-%d %H:%M:%S') if os_item.data_fechamento else ''
            ])
        return Response(
            output.getvalue(),
            mimetype='text/csv',
            headers={'Content-Disposition': 'attachment; filename=ordens_servico.csv'}
        )
    
    tecnicos = User.query.order_by(User.username).all()
    return render_template('ordens_servico.html', 
                          ordens=ordens, 
                          busca=busca,
                          status_filter=status_filter,
                          prioridade_filter=prioridade_filter,
                          tecnico_filter=tecnico_filter,
                          data_inicio=data_inicio,
                          data_fim=data_fim,
                          tecnicos=tecnicos)

@app.route('/ordens-servico/novo', methods=['GET', 'POST'])
@login_required
@permission_required('abrir_os')
def nova_ordem_servico():
    """Rota para criar nova ordem de serviço."""
    if request.method == 'POST':
        ativo_id = request.form.get('ativo_id')
        descricao_problema = request.form.get('descricao_problema')
        prioridade = request.form.get('prioridade', 'media')
        
        # Validar ativo
        ativo = db.session.get(Ativo, int(ativo_id))
        if not ativo:
            flash('Ativo não encontrado.', 'danger')
            return redirect(url_for('nova_ordem_servico'))
        if not _can_view_ativo(ativo):
            abort(403)
        
        # Validar foto antes obrigatória
        foto_antes_file = request.files.get('foto_antes')
        if not foto_antes_file or foto_antes_file.filename == '':
            flash('Foto ANTES é obrigatória.', 'danger')
            return redirect(url_for('nova_ordem_servico'))
        
        # Gerar número de OS
        numero_os = OrdemServico.gerar_numero_os()
        
        # Salvar foto antes
        try:
            foto_antes_path = save_uploaded_image(foto_antes_file, f'os_{numero_os}_antes')
        except ValueError as exc:
            flash(f'Erro na foto ANTES: {exc}', 'danger')
            return redirect(url_for('nova_ordem_servico'))
        
        # Criar OS
        os_servico = OrdemServico(
            numero_os=numero_os,
            ativo_id=ativo_id,
            descricao_problema=descricao_problema,
            prioridade=prioridade,
            status='aberta',
            foto_antes=foto_antes_path,
            usuario_abertura_id=current_user.id
        )
        db.session.add(os_servico)
        # Garante ID antes de registrar o log manual desta criação.
        db.session.flush()
        
        # Mudar status do ativo para "em_reparo" (Em manutenção)
        status_anterior = ativo.status
        ativo.status = 'em_reparo'
        
        # Criar histórico do ativo
        historico = AtivoHistorico(
            ativo_id=ativo.id,
            acao='abrir_os',
            usuario_id=current_user.id,
            dados_anteriores=json.dumps({'status': status_anterior}),
            dados_novos=json.dumps({'status': 'em_reparo', 'numero_os': numero_os})
        )
        db.session.add(historico)
        
        # Criar log de auditoria
        log = Log(
            usuario_id=current_user.id,
            acao='abrir_os',
            tabela='ordens_servico',
            registro_id=os_servico.id,
            dados_novos=json.dumps({
                'numero_os': numero_os,
                'ativo_id': ativo_id,
                'ativo_nome': ativo.nome,
                'prioridade': prioridade
            })
        )
        db.session.add(log)
        
        db.session.commit()
        if prioridade == 'urgente':
            send_operational_notification(
                'Nova OS urgente',
                f'OS {numero_os} foi aberta para o ativo {ativo.nome}.'
            )
        flash(f'Ordem de Serviço {numero_os} criada com sucesso!', 'success')
        return redirect(url_for('ordens_servico'))
    
    # Listar ativos disponíveis (não podem estar em reparo)
    ativos = _apply_ativo_scope(Ativo.query.filter(
        Ativo.excluido == False,
        Ativo.status == 'ativo'
    )).order_by(Ativo.numero_patrimonio).all()
    
    return render_template('ordens_servico_form.html', 
                          ordem_servico=None, 
                          ativos=ativos,
                          action='create')

@app.route('/ordens-servico/<int:os_id>')
@login_required
def ordem_servico_detalhes(os_id):
    """Rota para ver detalhes de uma ordem de serviço."""
    os_servico = get_or_404(OrdemServico, os_id)
    if not _can_view_os(os_servico):
        abort(403)
    # Get all users who can be assigned as technicians
    tecnicos = User.query.all()
    return render_template('ordens_servico_detalhes.html', ordem_servico=os_servico, tecnicos=tecnicos)


@app.route('/ordens-servico/kanban')
@login_required
def ordens_servico_kanban():
    """Quadro kanban das ordens de serviço."""
    statuses = ['aberta', 'em_andamento', 'aguardando_peca', 'finalizada']
    board = {}
    for status in statuses:
        board[status] = _apply_os_scope(OrdemServico.query.filter_by(status=status)).order_by(OrdemServico.data_abertura.desc()).all()
    return render_template('ordens_servico_kanban.html', board=board)


@app.route('/ordens-servico/<int:os_id>/status', methods=['POST'])
@login_required
@permission_required('abrir_os')
def atualizar_status_os_kanban(os_id):
    os_servico = get_or_404(OrdemServico, os_id)
    if not _can_view_os(os_servico):
        abort(403)
    status = (request.form.get('status') or '').strip()
    if status not in ['aberta', 'em_andamento', 'aguardando_peca', 'finalizada']:
        return jsonify({'error': 'Status inválido.'}), 400
    status_anterior = os_servico.status
    os_servico.status = status
    if status == 'finalizada':
        os_servico.data_fechamento = utcnow()
        os_servico.usuario_fechamento_id = current_user.id
        if os_servico.ativo:
            os_servico.ativo.status = 'ativo'
    elif os_servico.ativo and status_anterior == 'finalizada':
        os_servico.ativo.status = 'em_reparo'
        os_servico.data_fechamento = None
        os_servico.usuario_fechamento_id = None

    db.session.add(Log(
        usuario_id=current_user.id,
        acao='atualizar_status_kanban',
        tabela='ordens_servico',
        registro_id=os_servico.id,
        dados_anteriores=json.dumps({'status': status_anterior}),
        dados_novos=json.dumps({'status': status})
    ))
    db.session.commit()
    return jsonify({'ok': True, 'status': status})


@app.route('/ordens-servico/<int:os_id>/checklist', methods=['POST'])
@login_required
@permission_required('abrir_os')
def adicionar_checklist_os(os_id):
    os_servico = get_or_404(OrdemServico, os_id)
    if not _can_view_os(os_servico):
        abort(403)
    item = (request.form.get('item') or '').strip()
    observacao = (request.form.get('observacao') or '').strip()
    concluido = request.form.get('concluido') == 'true'
    if not item:
        flash('Item de checklist é obrigatório.', 'danger')
        return redirect(url_for('ordem_servico_detalhes', os_id=os_id))

    checklist = OrdemServicoChecklist(
        os_id=os_servico.id,
        item=item,
        observacao=observacao,
        concluido=concluido,
        usuario_id=current_user.id
    )
    db.session.add(checklist)
    db.session.commit()
    flash('Item de checklist adicionado.', 'success')
    return redirect(url_for('ordem_servico_detalhes', os_id=os_id))


@app.route('/ordens-servico/<int:os_id>/anexo', methods=['POST'])
@login_required
@permission_required('abrir_os')
def upload_anexo_os(os_id):
    os_servico = get_or_404(OrdemServico, os_id)
    if not _can_view_os(os_servico):
        abort(403)
    anexo = request.files.get('anexo')
    if not anexo or anexo.filename == '':
        flash('Selecione um arquivo de anexo.', 'danger')
        return redirect(url_for('ordem_servico_detalhes', os_id=os_id))
    try:
        image_path = save_uploaded_image(anexo, f'os_{os_servico.id}_anexo')
    except ValueError as exc:
        flash(f'Erro no anexo: {exc}', 'danger')
        return redirect(url_for('ordem_servico_detalhes', os_id=os_id))

    registro = OrdemServicoAnexo(
        os_id=os_servico.id,
        arquivo_path=image_path,
        nome_original=secure_filename(anexo.filename),
        usuario_id=current_user.id
    )
    db.session.add(registro)
    db.session.commit()
    flash('Anexo enviado com sucesso.', 'success')
    return redirect(url_for('ordem_servico_detalhes', os_id=os_id))


@app.route('/ordens-servico/<int:os_id>/laudo', methods=['POST'])
@login_required
@permission_required('finalizar_os')
def salvar_laudo_os(os_id):
    os_servico = get_or_404(OrdemServico, os_id)
    if not _can_view_os(os_servico):
        abort(403)
    conteudo = (request.form.get('conteudo') or '').strip()
    if not conteudo:
        flash('Conteúdo do laudo é obrigatório.', 'danger')
        return redirect(url_for('ordem_servico_detalhes', os_id=os_id))

    laudo = OrdemServicoLaudo.query.filter_by(os_id=os_servico.id).first()
    if not laudo:
        laudo = OrdemServicoLaudo(
            os_id=os_servico.id,
            conteudo=conteudo,
            usuario_id=current_user.id
        )
        db.session.add(laudo)
    else:
        laudo.conteudo = conteudo
        laudo.usuario_id = current_user.id
    db.session.commit()
    flash('Laudo salvo com sucesso.', 'success')
    return redirect(url_for('ordem_servico_detalhes', os_id=os_id))


@app.route('/ordens-servico/<int:os_id>/laudo.pdf')
@login_required
def laudo_pdf_os(os_id):
    os_servico = get_or_404(OrdemServico, os_id)
    if not _can_view_os(os_servico):
        abort(403)
    laudo = OrdemServicoLaudo.query.filter_by(os_id=os_servico.id).first_or_404()
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
    except Exception:
        return Response('Biblioteca de PDF indisponível.', status=501, mimetype='text/plain')

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 50
    linhas = [
        f'Laudo Técnico - {os_servico.numero_os}',
        f'Ativo: {os_servico.ativo.nome if os_servico.ativo else "-"}',
        f'Técnico: {os_servico.tecnico.username if os_servico.tecnico else "-"}',
        f'Data: {utcnow().strftime("%d/%m/%Y %H:%M")}',
        '',
    ] + laudo.conteudo.splitlines()
    pdf.setFont('Helvetica', 11)
    for linha in linhas:
        pdf.drawString(40, y, linha[:110])
        y -= 16
        if y < 40:
            pdf.showPage()
            pdf.setFont('Helvetica', 11)
            y = height - 50
    pdf.save()
    buffer.seek(0)
    return Response(
        buffer.getvalue(),
        mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename=laudo_{os_servico.numero_os}.pdf'}
    )

@app.route('/ordens-servico/<int:os_id>/atualizar', methods=['POST'])
@login_required
@permission_required('abrir_os')
def atualizar_ordem_servico(os_id):
    """Rota para atualizar ordem de serviço (atribuir técnico, mudar status)."""
    os_servico = get_or_404(OrdemServico, os_id)
    if not _can_view_os(os_servico):
        abort(403)
    
    tecnico_id = request.form.get('tecnico_id')
    status = request.form.get('status')
    prioridade = request.form.get('prioridade')
    
    # Salvar dados anteriores
    dados_anteriores = json.dumps({
        'tecnico_id': os_servico.tecnico_id,
        'status': os_servico.status,
        'prioridade': os_servico.prioridade
    })
    
    # Atualizar técnico
    if tecnico_id:
        os_servico.tecnico_id = int(tecnico_id)
    
    # Atualizar status
    if status and status != os_servico.status:
        os_servico.status = status
        
        # Se cancelar ou finalizar, reativar o ativo
        if status in ['finalizada', 'cancelada']:
            ativo = os_servico.ativo
            if ativo:
                ativo.status = 'ativo'
                
                # Criar histórico
                historico = AtivoHistorico(
                    ativo_id=ativo.id,
                    acao='os_' + status,
                    usuario_id=current_user.id,
                    dados_anteriores=json.dumps({'status': 'em_reparo'}),
                    dados_novos=json.dumps({'status': 'ativo', 'numero_os': os_servico.numero_os})
                )
                db.session.add(historico)
    
    # Atualizar prioridade
    if prioridade:
        os_servico.prioridade = prioridade
    
    # Criar log de auditoria
    log = Log(
        usuario_id=current_user.id,
        acao='atualizar',
        tabela='ordens_servico',
        registro_id=os_servico.id,
        dados_anteriores=dados_anteriores,
        dados_novos=json.dumps({
            'tecnico_id': os_servico.tecnico_id,
            'status': os_servico.status,
            'prioridade': os_servico.prioridade
        })
    )
    db.session.add(log)
    
    db.session.commit()
    flash('Ordem de Serviço atualizada com sucesso!', 'success')
    return redirect(url_for('ordem_servico_detalhes', os_id=os_id))

@app.route('/ordens-servico/<int:os_id>/finalizar', methods=['GET', 'POST'])
@login_required
@permission_required('finalizar_os')
def finalizar_ordem_servico(os_id):
    """Rota para finalizar ordem de serviço (requer foto DEPOIS e atualização opcional do ativo)."""
    os_servico = get_or_404(OrdemServico, os_id)
    if not _can_view_os(os_servico):
        abort(403)
    
    if request.method == 'POST':
        # Validar foto depois obrigatória
        foto_depois_file = request.files.get('foto_depois')
        if not foto_depois_file or foto_depois_file.filename == '':
            flash('Foto DEPOIS é obrigatória para finalizar a OS.', 'danger')
            return redirect(url_for('finalizar_ordem_servico', os_id=os_id))
        
        # Salvar foto depois
        try:
            foto_depois_path = save_uploaded_image(foto_depois_file, f'os_{os_servico.numero_os}_depois')
        except ValueError as exc:
            flash(f'Erro na foto DEPOIS: {exc}', 'danger')
            return redirect(url_for('finalizar_ordem_servico', os_id=os_id))
        
        # Salvar dados anteriores
        dados_anteriores = json.dumps({
            'status': os_servico.status,
            'foto_depois': os_servico.foto_depois
        })
        
        # Atualizar OS
        os_servico.status = 'finalizada'
        os_servico.foto_depois = foto_depois_path
        os_servico.data_fechamento = utcnow()
        os_servico.usuario_fechamento_id = current_user.id
        
        # Mudar status do ativo para "ativo"
        ativo = os_servico.ativo
        dados_ativo_anteriores = None
        dados_ativo_novos = None
        imagens_atualizadas = []
        
        if ativo:
            status_anterior = ativo.status
            
            # Verificar se o usuário quer atualizar os dados do ativo
            atualizar_ativo = request.form.get('atualizar_ativo') == 'on'
            
            if atualizar_ativo:
                # Salvar dados anteriores do ativo para histórico
                dados_ativo_anteriores = json.dumps({
                    'nome': ativo.nome,
                    'marca': ativo.marca,
                    'modelo': ativo.modelo,
                    'categoria_id': ativo.categoria_id,
                    'observacoes': ativo.observacoes
                })
                
                # Atualizar dados do ativo se fornecidos
                novo_nome = request.form.get('ativo_nome')
                nova_marca = request.form.get('ativo_marca')
                novo_modelo = request.form.get('ativo_modelo')
                nova_categoria_id = request.form.get('ativo_categoria_id')
                novas_observacoes = request.form.get('ativo_observacoes')
                
                if novo_nome:
                    ativo.nome = novo_nome
                if nova_marca:
                    ativo.marca = nova_marca
                if novo_modelo:
                    ativo.modelo = novo_modelo
                if nova_categoria_id:
                    ativo.categoria_id = int(nova_categoria_id)
                if novas_observacoes is not None:
                    ativo.observacoes = novas_observacoes
                
                # Atualizar imagens do ativo (opcional)
                for i in range(1, 5):
                    img_file = request.files.get(f'ativo_imagem_{i}')
                    if img_file and img_file.filename:
                        try:
                            image_path = save_uploaded_image(img_file, f'ativo_{ativo.id}_manut_{i}')
                            imagem_existente = AtivoImagem.query.filter_by(ativo_id=ativo.id, ordem=i).first()
                            if imagem_existente:
                                imagem_existente.imagem_path = image_path
                            else:
                                db.session.add(AtivoImagem(ativo_id=ativo.id, imagem_path=image_path, ordem=i))
                            imagens_atualizadas.append(i)
                        except ValueError as exc:
                            flash(f'Erro na imagem {i}: {exc}', 'warning')
                
                dados_ativo_novos = json.dumps({
                    'nome': ativo.nome,
                    'marca': ativo.marca,
                    'modelo': ativo.modelo,
                    'categoria_id': ativo.categoria_id,
                    'observacoes': ativo.observacoes,
                    'imagens_atualizadas': imagens_atualizadas
                })
            
            ativo.status = 'ativo'
            
            # Criar histórico do ativo (finalização OS)
            historico = AtivoHistorico(
                ativo_id=ativo.id,
                acao='finalizar_os',
                usuario_id=current_user.id,
                dados_anteriores=json.dumps({'status': status_anterior, 'numero_os': os_servico.numero_os}),
                dados_novos=json.dumps({'status': 'ativo', 'numero_os': os_servico.numero_os})
            )
            db.session.add(historico)
            
            # Se houve atualização de dados do ativo, criar histórico separado
            if atualizar_ativo and dados_ativo_novos:
                historico_atualizacao = AtivoHistorico(
                    ativo_id=ativo.id,
                    acao='atualizar_manutencao',
                    usuario_id=current_user.id,
                    dados_anteriores=dados_ativo_anteriores,
                    dados_novos=dados_ativo_novos
                )
                db.session.add(historico_atualizacao)
        
        # Criar log de auditoria
        log_dados_novos = {
            'status': 'finalizada',
            'foto_depois': foto_depois_path
        }
        if ativo and atualizar_ativo:
            log_dados_novos['ativo_atualizado'] = True
            log_dados_novos['imagens_atualizadas'] = imagens_atualizadas
            
        log = Log(
            usuario_id=current_user.id,
            acao='finalizar',
            tabela='ordens_servico',
            registro_id=os_servico.id,
            dados_anteriores=dados_anteriores,
            dados_novos=json.dumps(log_dados_novos)
        )
        db.session.add(log)
        
        db.session.commit()
        
        msg = f'Ordem de Serviço {os_servico.numero_os} finalizada com sucesso!'
        if ativo and atualizar_ativo:
            msg += ' Ativo atualizado com as novas informações!'
        flash(msg, 'success')
        return redirect(url_for('ordens_servico'))
    
    # Carregar categorias para o formulário
    categorias = Categoria.query.filter_by(ativa=True).all()
    return render_template('ordens_servico_form.html', 
                          ordem_servico=os_servico, 
                          action='finalize',
                          categorias=categorias)

@app.route('/ordens-servico/<int:os_id>/cancelar', methods=['POST'])
@login_required
@permission_required('abrir_os')
def cancelar_ordem_servico(os_id):
    """Rota para cancelar ordem de serviço."""
    os_servico = get_or_404(OrdemServico, os_id)
    if not _can_view_os(os_servico):
        abort(403)
    
    if os_servico.status == 'finalizada':
        flash('Não é possível cancelar uma OS já finalizada.', 'danger')
        return redirect(url_for('ordem_servico_detalhes', os_id=os_id))
    
    # Salvar dados anteriores
    dados_anteriores = json.dumps({'status': os_servico.status})
    
    # Cancelar OS
    os_servico.status = 'cancelada'
    os_servico.data_fechamento = utcnow()
    
    # Reativar o ativo
    ativo = os_servico.ativo
    if ativo:
        status_anterior = ativo.status
        ativo.status = 'ativo'
        
        # Criar histórico do ativo
        historico = AtivoHistorico(
            ativo_id=ativo.id,
            acao='cancelar_os',
            usuario_id=current_user.id,
            dados_anteriores=json.dumps({'status': status_anterior, 'numero_os': os_servico.numero_os}),
            dados_novos=json.dumps({'status': 'ativo', 'numero_os': os_servico.numero_os})
        )
        db.session.add(historico)
    
    # Criar log de auditoria
    log = Log(
        usuario_id=current_user.id,
        acao='cancelar',
        tabela='ordens_servico',
        registro_id=os_servico.id,
        dados_anteriores=dados_anteriores,
        dados_novos=json.dumps({'status': 'cancelada'})
    )
    db.session.add(log)
    
    db.session.commit()
    flash(f'Ordem de Serviço {os_servico.numero_os} cancelada!', 'success')
    return redirect(url_for('ordens_servico'))

# Executar aplicação
if __name__ == '__main__':
    init_db()
    print('\n' + '='*50)
    print('Sistema de Patrimônio Planet Internet')
    print('='*50)
    print('Servidor iniciado em: http://0.0.0.0:5000')
    print('='*50 + '\n')
    app.run(
        host=os.getenv('FLASK_HOST', '0.0.0.0'),
        port=int(os.getenv('FLASK_PORT', '5000')),
        debug=app.config['DEBUG']
    )


