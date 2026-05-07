from functools import wraps
from flask import abort
from flask_login import current_user
from flask import flash, redirect, url_for

def permission_required(permission_name):
    """
    Decorator para verificar se o usuário tem uma permissão específica.
    
    Uso:
        @permission_required('gerenciar_usuarios')
        def minha_funcao():
            ...
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                flash('Por favor, faça login para acessar esta página.', 'warning')
                return redirect(url_for('login'))
            
            if not current_user.has_permission(permission_name):
                flash('Você não tem permissão para acessar esta funcionalidade.', 'danger')
                abort(403)  # Forbidden
            
            return f(*args, **kwargs)
        return decorated_function
    return decorator

def role_required(role_name):
    """
    Decorator para verificar se o usuário tem um perfil específico.
    
    Uso:
        @role_required('Super Administrador')
        def minha_funcao():
            ...
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                flash('Por favor, faça login para acessar esta página.', 'warning')
                return redirect(url_for('login'))
            
            if not current_user.has_role(role_name):
                flash('Você não tem permissão para acessar esta funcionalidade.', 'danger')
                abort(403)  # Forbidden
            
            return f(*args, **kwargs)
        return decorated_function
    return decorator
