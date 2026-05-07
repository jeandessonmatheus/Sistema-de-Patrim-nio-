from flask import Blueprint

admin_bp = Blueprint('admin_module_bp', __name__)

# Migração gradual:
# rotas administrativas novas estão em admin_blueprint.py.
