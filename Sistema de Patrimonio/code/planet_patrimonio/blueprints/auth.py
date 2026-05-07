from flask import Blueprint

auth_bp = Blueprint('auth_bp', __name__)

# Migração gradual:
# mover rotas de autenticação de app.py para este módulo.
