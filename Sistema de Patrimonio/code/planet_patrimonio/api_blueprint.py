import os
import hashlib
import secrets
from functools import wraps
from datetime import timedelta
from flask import Blueprint, jsonify, request, current_app
from flask_login import current_user
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from sqlalchemy import func, or_

from models import db, User, Ativo, AtivoHistorico, AtivoInventario, OrdemServico, Setor, AtivoTransferencia, ApiRefreshToken, RateLimitBucket, utcnow

api_bp = Blueprint('api', __name__, url_prefix='/api')


def _serializer():
    return URLSafeTimedSerializer(current_app.config['SECRET_KEY'])


def generate_api_token(user_id):
    return _serializer().dumps({'user_id': user_id}, salt='api-auth')


def decode_api_token(token, max_age=86400):
    try:
        data = _serializer().loads(token, salt='api-auth', max_age=max_age)
        return data.get('user_id')
    except (BadSignature, SignatureExpired):
        return None


def api_auth_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        auth_header = request.headers.get('Authorization', '')
        if auth_header.startswith('Bearer '):
            token = auth_header.replace('Bearer ', '', 1).strip()
            user_id = decode_api_token(token)
            if not user_id:
                return jsonify({'error': 'Token inválido ou expirado'}), 401

            user = db.session.get(User, user_id)
            if not user:
                return jsonify({'error': 'Usuário não encontrado'}), 401

            request.api_user = user
            return fn(*args, **kwargs)

        # Fallback para sessão web autenticada (útil para app mobile via WebView).
        if getattr(current_user, 'is_authenticated', False):
            request.api_user = current_user
            return fn(*args, **kwargs)

        return jsonify({'error': 'Token ausente'}), 401

    return wrapper


def _api_is_global_viewer():
    user = getattr(request, 'api_user', None)
    if not user:
        return False
    return user.has_role('super_admin') or user.has_role('admin')


def _api_responsavel_setor_ids():
    user = getattr(request, 'api_user', None)
    if not user:
        return []
    return [s.id for s in Setor.query.filter(
        or_(Setor.responsavel_id == user.id, Setor.responsaveis.any(User.id == user.id))
    ).all()]


def _api_apply_ativo_scope(query):
    if _api_is_global_viewer():
        return query
    setor_ids = _api_responsavel_setor_ids()
    if setor_ids:
        return query.filter(Ativo.setor_id.in_(setor_ids))
    return query.filter(False)


def _api_apply_os_scope(query):
    if _api_is_global_viewer():
        return query
    setor_ids = _api_responsavel_setor_ids()
    if setor_ids:
        return query.join(Ativo, OrdemServico.ativo_id == Ativo.id).filter(Ativo.setor_id.in_(setor_ids))
    return query.filter(False)


def _api_apply_transfer_scope(query):
    if _api_is_global_viewer():
        return query
    setor_ids = _api_responsavel_setor_ids()
    if setor_ids:
        return query.filter(AtivoTransferencia.setor_destino_id.in_(setor_ids))
    return query.filter(False)


def _hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def _refresh_ttl_seconds() -> int:
    return int(os.getenv('API_REFRESH_EXPIRES_SECONDS', '2592000'))  # 30 dias


def _revoke_refresh_token(refresh_row: ApiRefreshToken):
    refresh_row.revoked = True
    refresh_row.revoked_at = utcnow()


def _issue_refresh_token(user: User) -> str:
    plain = secrets.token_urlsafe(48)
    row = ApiRefreshToken(
        user_id=user.id,
        token_hash=_hash_refresh_token(plain),
        expires_at=utcnow() + timedelta(seconds=_refresh_ttl_seconds()),
        revoked=False,
        ip=request.remote_addr,
        user_agent=(request.headers.get('User-Agent') or '')[:255]
    )
    db.session.add(row)
    return plain


def _is_v1_route() -> bool:
    return request.path.startswith('/api/v1/')


def _pagination_params(default_per_page=50, max_per_page=200):
    try:
        page = int(request.args.get('page', '1'))
    except ValueError:
        page = 1
    try:
        per_page = int(request.args.get('per_page', str(default_per_page)))
    except ValueError:
        per_page = default_per_page
    page = max(1, page)
    per_page = max(1, min(max_per_page, per_page))
    return page, per_page


def api_rate_limit(scope: str, limit: int, window_seconds: int):
    """Rate limit persistente em banco por IP+escopo."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            ip = request.remote_addr or 'unknown'
            key = f'{scope}:{ip}'
            now = utcnow()

            bucket = RateLimitBucket.query.filter_by(scope='api_blueprint', bucket_key=key).first()
            elapsed = 0
            if not bucket:
                bucket = RateLimitBucket(scope='api_blueprint', bucket_key=key, window_start=now, count=1)
                db.session.add(bucket)
                db.session.commit()
                return fn(*args, **kwargs)

            elapsed = (now - bucket.window_start).total_seconds()
            if elapsed >= window_seconds:
                bucket.window_start = now
                bucket.count = 1
            else:
                bucket.count += 1
            db.session.commit()

            if bucket.count > limit:
                retry_after = max(1, int(window_seconds - elapsed))
                response = jsonify({
                    'error': 'Muitas requisições. Tente novamente em instantes.',
                    'retry_after_seconds': retry_after
                })
                response.status_code = 429
                response.headers['Retry-After'] = str(retry_after)
                return response
            return fn(*args, **kwargs)
        return wrapper
    return decorator


@api_bp.route('/health', methods=['GET'])
@api_bp.route('/v1/health', methods=['GET'])
def health():
    return jsonify({'status': 'ok', 'version': 'v1' if _is_v1_route() else 'legacy'})


@api_bp.route('/ops/health', methods=['GET'])
@api_bp.route('/v1/ops/health', methods=['GET'])
@api_auth_required
def ops_health():
    pending_transferencias = _api_apply_transfer_scope(
        AtivoTransferencia.query.filter(AtivoTransferencia.status == 'solicitada')
    ).count()
    backlog_os = _api_apply_os_scope(
        OrdemServico.query.filter(OrdemServico.status.in_(['aberta', 'em_andamento', 'aguardando_peca']))
    ).count()
    return jsonify({
        'status': 'ok',
        'scope': 'v1' if _is_v1_route() else 'legacy',
        'backlog_os': backlog_os,
        'transferencias_pendentes': pending_transferencias,
        'generated_at': utcnow().isoformat()
    })


@api_bp.route('/login', methods=['POST'])
@api_bp.route('/v1/login', methods=['POST'])
def api_login():
    payload = request.get_json(silent=True) or {}
    username = payload.get('username')
    password = payload.get('password')
    if not username or not password:
        return jsonify({'error': 'username e password são obrigatórios'}), 400

    user = User.query.filter_by(username=username, ativo=True, excluido=False).first()
    if not user or not user.check_password(password):
        return jsonify({'error': 'Credenciais inválidas'}), 401

    token = generate_api_token(user.id)
    refresh_token = _issue_refresh_token(user)
    db.session.commit()
    return jsonify({
        'token': token,
        'expires_in_seconds': 86400,
        'refresh_token': refresh_token,
        'refresh_expires_in_seconds': _refresh_ttl_seconds(),
        'user': {
            'id': user.id,
            'username': user.username,
            'permissions': user.get_all_permissions()
        }
    })


@api_bp.route('/refresh', methods=['POST'])
@api_bp.route('/v1/refresh', methods=['POST'])
def api_refresh():
    payload = request.get_json(silent=True) or {}
    refresh_token = (payload.get('refresh_token') or '').strip()
    if not refresh_token:
        return jsonify({'error': 'refresh_token é obrigatório'}), 400

    token_hash = _hash_refresh_token(refresh_token)
    row = ApiRefreshToken.query.filter_by(token_hash=token_hash).first()
    if not row or row.revoked:
        return jsonify({'error': 'Refresh token inválido'}), 401
    if row.expires_at <= utcnow():
        return jsonify({'error': 'Refresh token expirado'}), 401

    user = db.session.get(User, row.user_id)
    if not user or not user.ativo or user.excluido:
        return jsonify({'error': 'Usuário inválido para refresh'}), 401

    _revoke_refresh_token(row)
    new_refresh = _issue_refresh_token(user)
    new_access = generate_api_token(user.id)
    db.session.commit()
    return jsonify({
        'token': new_access,
        'expires_in_seconds': 86400,
        'refresh_token': new_refresh,
        'refresh_expires_in_seconds': _refresh_ttl_seconds()
    })


@api_bp.route('/session-token', methods=['POST'])
@api_bp.route('/v1/session-token', methods=['POST'])
@api_auth_required
def api_session_token():
    user = getattr(request, 'api_user', None)
    if not user or not user.ativo or user.excluido:
        return jsonify({'error': 'Usuário inválido para emissão de token'}), 401

    refresh_token = _issue_refresh_token(user)
    token = generate_api_token(user.id)
    db.session.commit()
    return jsonify({
        'token': token,
        'expires_in_seconds': 86400,
        'refresh_token': refresh_token,
        'refresh_expires_in_seconds': _refresh_ttl_seconds(),
        'user': {
            'id': user.id,
            'username': user.username,
            'permissions': user.get_all_permissions()
        }
    })


@api_bp.route('/logout', methods=['POST'])
@api_bp.route('/v1/logout', methods=['POST'])
def api_logout():
    payload = request.get_json(silent=True) or {}
    refresh_token = (payload.get('refresh_token') or '').strip()
    if not refresh_token:
        return jsonify({'ok': True})
    token_hash = _hash_refresh_token(refresh_token)
    row = ApiRefreshToken.query.filter_by(token_hash=token_hash).first()
    if row and not row.revoked:
        _revoke_refresh_token(row)
        db.session.commit()
    return jsonify({'ok': True})


@api_bp.route('/dashboard', methods=['GET'])
@api_bp.route('/v1/dashboard', methods=['GET'])
@api_auth_required
def dashboard_data():
    total_ativos = _api_apply_ativo_scope(Ativo.query.filter(Ativo.excluido == False)).count()
    abertas = _api_apply_os_scope(OrdemServico.query.filter(OrdemServico.status == 'aberta')).count()
    backlog = _api_apply_os_scope(OrdemServico.query.filter(OrdemServico.status.in_(['aberta', 'em_andamento', 'aguardando_peca']))).count()
    por_setor_query = (
        Setor.query.with_entities(Setor.nome, func.count(Ativo.id))
        .join(Ativo, Ativo.setor_id == Setor.id)
        .filter(Ativo.excluido == False)
    )
    if not _api_is_global_viewer():
        setor_ids = _api_responsavel_setor_ids()
        if setor_ids:
            por_setor_query = por_setor_query.filter(Ativo.setor_id.in_(setor_ids))
    por_setor = por_setor_query.group_by(Setor.nome).all()
    return jsonify({
        'total_ativos': total_ativos,
        'os_abertas': abertas,
        'os_backlog': backlog,
        'ativos_por_setor': [{'setor': nome, 'total': total} for nome, total in por_setor]
    })


@api_bp.route('/ativos', methods=['GET'])
@api_bp.route('/v1/ativos', methods=['GET'])
@api_auth_required
def ativos_data():
    busca = request.args.get('busca', '')
    query = _api_apply_ativo_scope(Ativo.query.filter(Ativo.excluido == False))
    if busca:
        query = query.filter((Ativo.numero_patrimonio.contains(busca)) | (Ativo.nome.contains(busca)))
    ordered = query.order_by(Ativo.updated_at.desc())
    if _is_v1_route():
        page, per_page = _pagination_params()
        total = ordered.count()
        ativos = ordered.offset((page - 1) * per_page).limit(per_page).all()
        items = [
            {
                'id': a.id,
                'numero_patrimonio': a.numero_patrimonio,
                'nome': a.nome,
                'status': a.status,
                'categoria': a.categoria.nome if a.categoria else None,
                'setor': a.setor.nome if a.setor else None,
                'updated_at': a.updated_at.isoformat() if a.updated_at else None
            } for a in ativos
        ]
        return jsonify({
            'items': items,
            'pagination': {
                'page': page,
                'per_page': per_page,
                'total': total,
                'pages': (total + per_page - 1) // per_page
            }
        })
    ativos = ordered.limit(200).all()
    return jsonify([
        {
            'id': a.id,
            'numero_patrimonio': a.numero_patrimonio,
            'nome': a.nome,
            'status': a.status,
            'categoria': a.categoria.nome if a.categoria else None,
            'setor': a.setor.nome if a.setor else None,
            'updated_at': a.updated_at.isoformat() if a.updated_at else None
        } for a in ativos
    ])


@api_bp.route('/ativos/<int:ativo_id>', methods=['GET'])
@api_bp.route('/v1/ativos/<int:ativo_id>', methods=['GET'])
@api_auth_required
def ativo_detail_data(ativo_id):
    ativo = _api_apply_ativo_scope(Ativo.query.filter(Ativo.excluido == False, Ativo.id == ativo_id)).first()
    if not ativo:
        return jsonify({'error': 'Ativo não encontrado'}), 404

    historico = [{
        'id': h.id,
        'acao': h.acao,
        'usuario': h.usuario.username if h.usuario else None,
        'timestamp': h.timestamp.isoformat() if h.timestamp else None,
        'dados_anteriores': h.dados_anteriores,
        'dados_novos': h.dados_novos
    } for h in ativo.historico[:20]]

    imagens = [{
        'id': img.id,
        'path': img.imagem_path,
        'ordem': img.ordem
    } for img in ativo.imagens]

    transferencias = [{
        'id': t.id,
        'status': t.status,
        'setor_origem': t.setor_origem.nome if t.setor_origem else None,
        'setor_destino': t.setor_destino.nome if t.setor_destino else None,
        'created_at': t.created_at.isoformat() if t.created_at else None
    } for t in sorted(ativo.transferencias, key=lambda x: x.created_at or utcnow(), reverse=True)[:10]]

    return jsonify({
        'id': ativo.id,
        'numero_patrimonio': ativo.numero_patrimonio,
        'nome': ativo.nome,
        'marca': ativo.marca,
        'modelo': ativo.modelo,
        'status': ativo.status,
        'observacoes': ativo.observacoes,
        'fornecedor': ativo.fornecedor,
        'nota_fiscal': ativo.nota_fiscal,
        'valor_compra': float(ativo.valor_compra) if ativo.valor_compra is not None else None,
        'data_compra': ativo.data_compra.isoformat() if ativo.data_compra else None,
        'garantia_ate': ativo.garantia_ate.isoformat() if ativo.garantia_ate else None,
        'garantia_status': ativo.garantia_status,
        'vida_util_meses': ativo.vida_util_meses,
        'depreciacao_percentual': ativo.depreciacao_percentual,
        'valor_atual_estimado': ativo.valor_atual_estimado,
        'categoria': ativo.categoria.nome if ativo.categoria else None,
        'setor': ativo.setor.nome if ativo.setor else None,
        'created_at': ativo.created_at.isoformat() if ativo.created_at else None,
        'updated_at': ativo.updated_at.isoformat() if ativo.updated_at else None,
        'historico': historico,
        'imagens': imagens,
        'transferencias': transferencias
    })


@api_bp.route('/ordens-servico', methods=['GET'])
@api_bp.route('/v1/ordens-servico', methods=['GET'])
@api_auth_required
def ordens_data():
    status_filter = request.args.get('status', '')
    prioridade = request.args.get('prioridade', '')
    query = _api_apply_os_scope(OrdemServico.query)
    if status_filter:
        query = query.filter(OrdemServico.status == status_filter)
    if prioridade:
        query = query.filter(OrdemServico.prioridade == prioridade)
    ordered = query.order_by(OrdemServico.data_abertura.desc())
    if _is_v1_route():
        page, per_page = _pagination_params()
        total = ordered.count()
        ordens = ordered.offset((page - 1) * per_page).limit(per_page).all()
        items = [
            {
                'id': os.id,
                'numero_os': os.numero_os,
                'ativo': os.ativo.nome if os.ativo else None,
                'prioridade': os.prioridade,
                'status': os.status,
                'atrasada': os.atrasada,
                'sla_horas': os.sla_horas,
                'prazo_sla': os.prazo_sla.isoformat() if os.prazo_sla else None
            } for os in ordens
        ]
        return jsonify({
            'items': items,
            'pagination': {
                'page': page,
                'per_page': per_page,
                'total': total,
                'pages': (total + per_page - 1) // per_page
            }
        })
    ordens = ordered.limit(200).all()
    return jsonify([
        {
            'id': os.id,
            'numero_os': os.numero_os,
            'ativo': os.ativo.nome if os.ativo else None,
            'prioridade': os.prioridade,
            'status': os.status,
            'atrasada': os.atrasada,
            'sla_horas': os.sla_horas,
            'prazo_sla': os.prazo_sla.isoformat() if os.prazo_sla else None
        } for os in ordens
    ])


@api_bp.route('/ordens-servico/<int:os_id>', methods=['GET'])
@api_bp.route('/v1/ordens-servico/<int:os_id>', methods=['GET'])
@api_auth_required
def ordem_detail_data(os_id):
    ordem = _api_apply_os_scope(OrdemServico.query.filter(OrdemServico.id == os_id)).first()
    if not ordem:
        return jsonify({'error': 'Ordem de serviço não encontrada'}), 404

    checklist = [{
        'id': item.id,
        'item': item.item,
        'concluido': item.concluido,
        'observacao': item.observacao,
        'usuario': item.usuario.username if item.usuario else None,
        'created_at': item.created_at.isoformat() if item.created_at else None
    } for item in ordem.checklist_itens]

    anexos = [{
        'id': anexo.id,
        'nome_original': anexo.nome_original,
        'arquivo_path': anexo.arquivo_path,
        'usuario': anexo.usuario.username if anexo.usuario else None,
        'created_at': anexo.created_at.isoformat() if anexo.created_at else None
    } for anexo in ordem.anexos]

    laudo = None
    if ordem.laudo:
        laudo = {
            'conteudo': ordem.laudo.conteudo,
            'usuario': ordem.laudo.usuario.username if ordem.laudo.usuario else None,
            'updated_at': ordem.laudo.updated_at.isoformat() if ordem.laudo.updated_at else None
        }

    return jsonify({
        'id': ordem.id,
        'numero_os': ordem.numero_os,
        'ativo': {
            'id': ordem.ativo.id if ordem.ativo else None,
            'nome': ordem.ativo.nome if ordem.ativo else None,
            'numero_patrimonio': ordem.ativo.numero_patrimonio if ordem.ativo else None
        },
        'descricao_problema': ordem.descricao_problema,
        'prioridade': ordem.prioridade,
        'status': ordem.status,
        'atrasada': ordem.atrasada,
        'sla_horas': ordem.sla_horas,
        'prazo_sla': ordem.prazo_sla.isoformat() if ordem.prazo_sla else None,
        'tecnico': ordem.tecnico.username if ordem.tecnico else None,
        'foto_antes': ordem.foto_antes,
        'foto_depois': ordem.foto_depois,
        'data_abertura': ordem.data_abertura.isoformat() if ordem.data_abertura else None,
        'data_fechamento': ordem.data_fechamento.isoformat() if ordem.data_fechamento else None,
        'usuario_abertura': ordem.usuario_abertura.username if ordem.usuario_abertura else None,
        'usuario_fechamento': ordem.usuario_fechamento.username if ordem.usuario_fechamento else None,
        'checklist': checklist,
        'anexos': anexos,
        'laudo': laudo
    })


@api_bp.route('/ordens-servico/kanban', methods=['GET'])
@api_bp.route('/v1/ordens-servico/kanban', methods=['GET'])
@api_auth_required
def ordens_kanban():
    statuses = ['aberta', 'em_andamento', 'aguardando_peca', 'finalizada']
    board = {}
    for status in statuses:
        ordens = _api_apply_os_scope(OrdemServico.query.filter(OrdemServico.status == status)).order_by(OrdemServico.data_abertura.desc()).limit(100).all()
        board[status] = [{
            'id': os.id,
            'numero_os': os.numero_os,
            'prioridade': os.prioridade,
            'atrasada': os.atrasada,
            'ativo': os.ativo.nome if os.ativo else None
        } for os in ordens]
    return jsonify(board)


@api_bp.route('/alertas', methods=['GET'])
@api_bp.route('/v1/alertas', methods=['GET'])
@api_auth_required
@api_rate_limit(scope='api_alertas', limit=int(os.getenv('API_ALERTAS_RATE_LIMIT', '120')), window_seconds=int(os.getenv('API_ALERTAS_RATE_WINDOW_SECONDS', '60')))
def alertas_data():
    now = utcnow()
    transferencia_horas = int(os.getenv('ALERTA_TRANSFERENCIA_HORAS', '24'))
    limite_confirmacao = now - timedelta(hours=transferencia_horas)

    pendentes_query = _api_apply_os_scope(
        OrdemServico.query.filter(OrdemServico.status.in_(['aberta', 'em_andamento', 'aguardando_peca']))
    )
    os_urgentes_query = pendentes_query.filter(func.lower(OrdemServico.prioridade) == 'urgente')
    os_urgentes = os_urgentes_query.order_by(OrdemServico.data_abertura.asc()).limit(10).all()
    os_urgentes_count = os_urgentes_query.count()

    late_thresholds = [
        (func.lower(OrdemServico.prioridade) == 'urgente', now - timedelta(hours=8)),
        (func.lower(OrdemServico.prioridade) == 'alta', now - timedelta(hours=24)),
        (func.lower(OrdemServico.prioridade) == 'media', now - timedelta(hours=48)),
        (func.lower(OrdemServico.prioridade) == 'baixa', now - timedelta(hours=72)),
    ]
    atraso_filters = []
    for condition, threshold in late_thresholds:
        atraso_filters.append(condition & (OrdemServico.data_abertura <= threshold))
    os_atrasadas_query = pendentes_query.filter(or_(*atraso_filters))
    os_atrasadas = os_atrasadas_query.order_by(OrdemServico.data_abertura.asc()).limit(10).all()
    os_atrasadas_count = os_atrasadas_query.count()

    trf_query = _api_apply_transfer_scope(
        AtivoTransferencia.query.filter(AtivoTransferencia.status == 'solicitada')
    ).filter(AtivoTransferencia.created_at <= limite_confirmacao)
    trf_items = trf_query.order_by(AtivoTransferencia.created_at.asc()).limit(10).all()

    return jsonify({
        'resumo': {
            'os_urgentes': os_urgentes_count,
            'os_atrasadas': os_atrasadas_count,
            'transferencias_sem_confirmacao': trf_query.count(),
            'transferencia_horas_limite': transferencia_horas
        },
        'os_urgentes': [{
            'id': o.id,
            'numero_os': o.numero_os,
            'ativo': o.ativo.nome if o.ativo else None,
            'status': o.status,
            'prioridade': o.prioridade
        } for o in os_urgentes],
        'os_atrasadas': [{
            'id': o.id,
            'numero_os': o.numero_os,
            'ativo': o.ativo.nome if o.ativo else None,
            'status': o.status,
            'prioridade': o.prioridade
        } for o in os_atrasadas[:10]],
        'transferencias_sem_confirmacao': [{
            'id': t.id,
            'ativo': t.ativo.nome if t.ativo else None,
            'patrimonio': t.ativo.numero_patrimonio if t.ativo else None,
            'setor_destino': t.setor_destino.nome if t.setor_destino else None,
            'created_at': t.created_at.isoformat() if t.created_at else None
        } for t in trf_items]
    })


@api_bp.route('/inventario-sync', methods=['POST'])
@api_bp.route('/v1/inventario-sync', methods=['POST'])
@api_auth_required
def inventario_sync():
    user = getattr(request, 'api_user', None)
    payload = request.get_json(silent=True) or {}
    items = payload.get('items') or []
    if not isinstance(items, list):
        return jsonify({'error': 'items deve ser uma lista'}), 400

    synced = []
    errors = []
    for index, item in enumerate(items):
        numero = str(item.get('numero_patrimonio') or '').strip()
        if not numero:
            errors.append({'index': index, 'error': 'numero_patrimonio obrigatório'})
            continue
        ativo = _api_apply_ativo_scope(
            Ativo.query.filter(Ativo.excluido == False, Ativo.numero_patrimonio == numero)
        ).first()
        status = str(item.get('status_conferencia') or 'encontrado').strip()[:30]
        observacao = str(item.get('observacao') or '').strip()
        registro = AtivoInventario(
            ativo_id=ativo.id if ativo else None,
            numero_patrimonio=numero,
            status_conferencia=status,
            observacao=observacao,
            origem='android_offline',
            usuario_id=user.id if user else None
        )
        db.session.add(registro)
        if ativo:
            ativo.updated_at = utcnow()
            db.session.add(AtivoHistorico(
                ativo_id=ativo.id,
                acao='inventario_offline',
                usuario_id=user.id,
                dados_novos=str({
                    'status_conferencia': status,
                    'observacao': observacao,
                    'origem': 'android_offline'
                })
            ))
        synced.append({'numero_patrimonio': numero, 'ativo_encontrado': bool(ativo)})

    db.session.commit()
    return jsonify({'ok': True, 'synced': synced, 'errors': errors})
