# Migrações (Alembic/Flask-Migrate)

Fluxo recomendado:

1. Instalar dependências:

```bash
pip install -r requirements.txt
```

2. Inicializar migrações (uma vez):

```bash
flask --app manage.py db init
```

3. Gerar migração:

```bash
flask --app manage.py db migrate -m "nova estrutura"
```

4. Aplicar migração:

```bash
flask --app manage.py db upgrade
```

Observação:
- Em ambiente já em produção, execute `upgrade` sempre antes de subir aplicação nova.
