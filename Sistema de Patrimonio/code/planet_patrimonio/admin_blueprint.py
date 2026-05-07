import csv
import io
import json
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, Response, jsonify
from flask_login import login_required

from decorators import role_required
from models import Log, User

admin_bp = Blueprint('admin_bp', __name__)


@admin_bp.route('/auditoria')
@login_required
@role_required('super_admin')
def auditoria():
    """Trilha de auditoria somente leitura com filtros e export."""
    usuario_id = request.args.get('usuario_id', '')
    tabela = request.args.get('tabela', '')
    acao = request.args.get('acao', '')
    data_inicio = request.args.get('data_inicio', '')
    data_fim = request.args.get('data_fim', '')
    export_format = request.args.get('export', '')

    query = Log.query
    if usuario_id:
        query = query.filter(Log.usuario_id == int(usuario_id))
    if tabela:
        query = query.filter(Log.tabela == tabela)
    if acao:
        query = query.filter(Log.acao == acao)
    if data_inicio:
        try:
            query = query.filter(Log.data_hora >= datetime.strptime(data_inicio, '%Y-%m-%d'))
        except ValueError:
            pass
    if data_fim:
        try:
            fim = datetime.strptime(data_fim, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(Log.data_hora < fim)
        except ValueError:
            pass

    logs = query.order_by(Log.data_hora.desc()).limit(1000).all()

    if export_format == 'csv':
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['ID', 'Data', 'Usuario', 'Acao', 'Tabela', 'Registro ID', 'IP', 'Dados Anteriores', 'Dados Novos'])
        for l in logs:
            writer.writerow([
                l.id,
                l.data_hora.strftime('%Y-%m-%d %H:%M:%S') if l.data_hora else '',
                l.usuario.username if l.usuario else '',
                l.acao,
                l.tabela,
                l.registro_id,
                l.ip or '',
                l.dados_anteriores or '',
                l.dados_novos or ''
            ])
        return Response(
            output.getvalue(),
            mimetype='text/csv',
            headers={'Content-Disposition': 'attachment; filename=auditoria.csv'}
        )

    if export_format == 'json':
        return jsonify([
            {
                'id': l.id,
                'data_hora': l.data_hora.isoformat() if l.data_hora else None,
                'usuario': l.usuario.username if l.usuario else None,
                'acao': l.acao,
                'tabela': l.tabela,
                'registro_id': l.registro_id,
                'ip': l.ip,
                'dados_anteriores': json.loads(l.dados_anteriores) if l.dados_anteriores else None,
                'dados_novos': json.loads(l.dados_novos) if l.dados_novos else None,
            } for l in logs
        ])

    usuarios = User.query.order_by(User.username).all()
    tabelas = [t[0] for t in Log.query.with_entities(Log.tabela).distinct().all() if t[0]]
    acoes = [a[0] for a in Log.query.with_entities(Log.acao).distinct().all() if a[0]]
    return render_template(
        'auditoria.html',
        logs=logs,
        usuarios=usuarios,
        tabelas=tabelas,
        acoes=acoes,
        usuario_id=usuario_id,
        tabela=tabela,
        acao=acao,
        data_inicio=data_inicio,
        data_fim=data_fim
    )
