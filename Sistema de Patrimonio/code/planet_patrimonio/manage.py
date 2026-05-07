from app import app, db  # noqa: F401

# Arquivo de entrada para comandos Flask:
# flask --app manage.py db init
# flask --app manage.py db migrate -m "mensagem"
# flask --app manage.py db upgrade

if __name__ == '__main__':
    app.run()
