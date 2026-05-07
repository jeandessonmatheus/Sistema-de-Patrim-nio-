# Guia de implantação em produção

Este guia assume um servidor Linux com domínio apontando para o servidor, Nginx como proxy HTTPS e Gunicorn servindo o Flask.

## 1. Preparar servidor

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip nginx certbot python3-certbot-nginx postgresql-client
```

Copie o projeto para o servidor e entre no backend:

```bash
cd /opt/planet_patrimonio
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
```

## 2. Configurar ambiente

Crie `.env` a partir de `.env.example` e ajuste:

```env
FLASK_ENV=production
FLASK_DEBUG=0
SECRET_KEY=gere_uma_chave_com_64_caracteres
APP_BASE_URL=https://patrimonio.seudominio.com
FORCE_HTTPS=1
TRUST_PROXY_HEADERS=1
SESSION_COOKIE_SECURE=1
ADMIN_USERNAME=admin
ADMIN_PASSWORD=uma_senha_longa_unica_com_simbolos
ADMIN_EMAIL=admin@seudominio.com
DATABASE_URL=sqlite:///planet_patrimonio.db
```

Se o volume crescer, troque para PostgreSQL:

```env
DATABASE_URL=postgresql+psycopg://usuario:senha@localhost:5432/planet_patrimonio
```

## 3. Serviço systemd

Crie `/etc/systemd/system/planet-patrimonio.service`:

```ini
[Unit]
Description=Planet Patrimonio
After=network.target

[Service]
WorkingDirectory=/opt/planet_patrimonio
EnvironmentFile=/opt/planet_patrimonio/.env
ExecStart=/opt/planet_patrimonio/.venv/bin/gunicorn --workers 3 --bind 127.0.0.1:8000 wsgi:application
Restart=always
User=www-data
Group=www-data

[Install]
WantedBy=multi-user.target
```

Ative:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now planet-patrimonio
```

## 4. Nginx com HTTPS

Crie `/etc/nginx/sites-available/planet-patrimonio`:

```nginx
server {
    listen 80;
    server_name patrimonio.seudominio.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/planet-patrimonio /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d patrimonio.seudominio.com
```

Depois do certificado, mantenha `FORCE_HTTPS=1` no `.env`.

## 5. Backup automático

Windows:

```powershell
.\scripts\install_backup_task.ps1 -Time "02:00" -RetentionDays 14
```

Linux com cron:

```cron
0 2 * * * cd /opt/planet_patrimonio && ./scripts/backup_db.sh >> /var/log/planet-backup.log 2>&1
```

Para PostgreSQL, instale `pg_dump` e mantenha `DATABASE_URL` configurada no ambiente.

## 6. Checklist antes de entregar

```powershell
.\scripts\pre_delivery.ps1
```

Use `-SkipAndroid` quando quiser rodar apenas o backend:

```powershell
.\scripts\pre_delivery.ps1 -SkipAndroid
```
