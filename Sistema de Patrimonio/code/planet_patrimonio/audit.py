"""
Sistema de Auditoria Global Automática

Este módulo implementa logging automático para todas as alterações no banco de dados
usando eventos SQLAlchemy. Toda criação, edição e exclusão será registrada
automaticamente na tabela de auditoria.
"""

import json
from flask import request, g
from sqlalchemy import event
from sqlalchemy.orm import Session
from models import db, Log

# Modelos a serem ignorados na auditoria (modelos internos do sistema)
AUDIT_BLACKLIST = [
    'Log',           # Não auditar os logs de auditoria
    'Permission',   # Não auditar permissões
    'role_permissions',
    'user_roles',
]

def get_client_ip():
    """
    Obtém o IP do cliente a partir da requisição Flask.
    Suporta IPv4, IPv6 e proxies.
    """
    # Verificar se estamos em contexto de requisição
    if hasattr(request, 'environ'):
        # Tentar obter IP real do cliente (considerando proxies)
        # Check for proxy headers
        if request.environ.get('HTTP_X_FORWARDED_FOR'):
            # Multiple proxies - take the first one
            ip = request.environ['HTTP_X_FORWARDED_FOR'].split(',')[0].strip()
        elif request.environ.get('HTTP_X_REAL_IP'):
            ip = request.environ['HTTP_X_REAL_IP']
        elif request.environ.get('REMOTE_ADDR'):
            ip = request.environ['REMOTE_ADDR']
        else:
            ip = '127.0.0.1'  # Default to localhost
        return ip
    return '127.0.0.1'


def get_current_user_id():
    """
    Obtém o ID do usuário atual logado.
    Retorna None se não houver usuário autenticado.
    """
    from flask_login import current_user
    if hasattr(current_user, 'is_authenticated') and current_user.is_authenticated:
        return current_user.id
    return None


def serialize_model_attrs(obj):
    """
    Serializa os atributos de um modelo para JSON.
    Ignora atributos internos do SQLAlchemy.
    """
    result = {}
    for col in obj.__table__.columns:
        # Ignorar colunas internas
        if col.name.startswith('_'):
            continue
        
        value = getattr(obj, col.name)
        
        # Converter datetime para string ISO
        if hasattr(value, 'isoformat'):
            value = value.isoformat()
        # Converter bytes para string
        elif isinstance(value, bytes):
            value = value.decode('utf-8', errors='ignore')
        
        result[col.name] = value
    
    return result


def create_audit_log(session, user_id, action, module, record_id, old_data=None, new_data=None):
    """
    Cria um registro de auditoria.
    
    Args:
        session: Sessão do banco de dados
        user_id: ID do usuário que realizou a ação
        action: Ação realizada (criar, editar, excluir)
        module: Nome do módulo/tabela
        record_id: ID do registro afetado
        old_data: Dados anteriores (dict)
        new_data: Dados novos (dict)
    """
    # Obter IP do cliente
    try:
        ip = get_client_ip()
    except:
        ip = '127.0.0.1'
    
    # Serializar dados para JSON
    old_data_json = json.dumps(old_data, ensure_ascii=False) if old_data else None
    new_data_json = json.dumps(new_data, ensure_ascii=False) if new_data else None
    
    # Criar log de auditoria
    audit_log = Log(
        usuario_id=user_id,
        acao=action,
        tabela=module,
        registro_id=record_id,
        dados_anteriores=old_data_json,
        dados_novos=new_data_json,
        ip=ip
    )
    
    session.add(audit_log)


def setup_audit_listeners():
    """
    Configura os listeners de eventos SQLAlchemy para auditoria automática.
    Este método deve ser chamado após a inicialização do app Flask.
    """
    
    @event.listens_for(Session, "before_flush")
    def receive_before_flush(session, flush_context, instances):
        """
        Listener executado antes do flush.
        Armazena o estado atual dos objetos para comparação posterior.
        """
        # Armazenar estado anterior dos objetos modificados
        session._audit_old_state = {}
        
        for obj in session.dirty:
            # Verificar se é um modelo válido para auditoria
            model_name = obj.__class__.__name__
            if model_name in AUDIT_BLACKLIST:
                continue
            
            # Armazenar estado anterior
            try:
                session._audit_old_state[obj] = serialize_model_attrs(obj)
            except:
                pass
    
    @event.listens_for(Session, "after_flush")
    def receive_after_flush(session, flush_context):
        """
        Listener executado após o flush.
        Compara estados anterior e atual para criar logs de auditoria.
        """
        # Obter user_id do contexto atual
        user_id = get_current_user_id()
        
        # Se não houver usuário logado, tentar obter do contexto g
        if not user_id and hasattr(g, 'user_id'):
            user_id = g.user_id
        
        # Se ainda não tiver usuário, usar um ID padrão ou None
        if not user_id:
            user_id = 1  # Usuário sistema
        
        # Processar objetos inseridos
        for obj in session.new:
            model_name = obj.__class__.__name__
            if model_name in AUDIT_BLACKLIST:
                continue
            
            try:
                new_data = serialize_model_attrs(obj)
                record_id = obj.id
                
                if record_id:  # Only log if record has an ID
                    create_audit_log(
                        session=session,
                        user_id=user_id,
                        action='criar',
                        module=model_name,
                        record_id=record_id,
                        new_data=new_data
                    )
            except Exception as e:
                print(f"Erro ao criar log de auditoria (insert): {e}")
        
        # Processar objetos modificados
        old_states = getattr(session, '_audit_old_state', {})
        
        for obj in session.dirty:
            model_name = obj.__class__.__name__
            if model_name in AUDIT_BLACKLIST:
                continue
            
            try:
                old_data = old_states.get(obj)
                new_data = serialize_model_attrs(obj)
                record_id = obj.id
                
                if record_id and old_data != new_data:  # Only log if there are changes
                    create_audit_log(
                        session=session,
                        user_id=user_id,
                        action='editar',
                        module=model_name,
                        record_id=record_id,
                        old_data=old_data,
                        new_data=new_data
                    )
            except Exception as e:
                print(f"Erro ao criar log de auditoria (update): {e}")
        
        # Processar objetos excluídos
        for obj in session.deleted:
            model_name = obj.__class__.__name__
            if model_name in AUDIT_BLACKLIST:
                continue
            
            try:
                old_data = serialize_model_attrs(obj)
                record_id = obj.id
                
                if record_id:
                    create_audit_log(
                        session=session,
                        user_id=user_id,
                        action='excluir',
                        module=model_name,
                        record_id=record_id,
                        old_data=old_data
                    )
            except Exception as e:
                print(f"Erro ao criar log de auditoria (delete): {e}")
        
        # Limpar estado antigo
        session._audit_old_state = {}


def init_audit_system(app):
    """
    Inicializa o sistema de auditoria com o app Flask.
    Deve ser chamado após a criação do app e db.
    
    Args:
        app: Instância do Flask app
    """
    with app.app_context():
        setup_audit_listeners()
        print("Sistema de auditoria global inicializado com sucesso!")
