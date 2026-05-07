# Sistema de Patrimônio Planet Internet

Sistema web para controlar patrimônio, setores, usuários, transferências de equipamentos e ordens de serviço da Planet Internet.

## Explicando como se fosse para uma criança de 10 anos

Imagine que a empresa tem muitos objetos importantes: computadores, roteadores, ferramentas, caixas, antenas e outros equipamentos.

Cada objeto ganha uma plaquinha com um número, como `PAT-000001`. Esse número é como o "nome secreto" do objeto dentro do sistema.

O sistema ajuda a responder perguntas simples:

- Onde está esse equipamento?
- Quem é responsável por ele?
- Ele está funcionando ou está em manutenção?
- Ele mudou de setor?
- Alguém abriu uma ordem de serviço para consertar?
- Quem mexeu nele e quando?

É como um caderno inteligente da empresa. Só que, em vez de escrever tudo à mão, as pessoas usam telas, botões, filtros, fotos e relatórios.

## O que o sistema faz

- Login de usuários com senha protegida.
- Controle de perfis e permissões.
- Cadastro de setores e responsáveis.
- Cadastro de ativos/patrimônios com número automático.
- Fotos dos ativos.
- Histórico de mudanças dos ativos.
- Transferência de ativos entre setores com aprovação.
- Baixa de ativo com motivo obrigatório.
- Ordens de serviço com foto antes e depois.
- Prioridade e SLA das ordens de serviço.
- Checklist técnico, anexos e laudo em PDF.
- Dashboard com indicadores, gráficos e alertas.
- Busca global.
- Exportação CSV.
- Auditoria de ações importantes.
- API REST para integração e aplicativo Android.
- Healthcheck e métricas operacionais.

## Como ele foi feito

O sistema foi feito com Python e Flask.

O Flask cuida das páginas, rotas, login e regras do sistema. O banco de dados usa SQLAlchemy, que permite salvar usuários, ativos, setores, ordens de serviço e logs em tabelas.

A interface web usa HTML, Bootstrap 5, Bootstrap Icons, CSS próprio e Chart.js para gráficos do dashboard.

Também existe um app Android separado. Ele abre o sistema web em uma WebView e tem algumas telas nativas para listar ativos, ordens de serviço, detalhes e alertas usando a API `/api/v1`.

## Tecnologias

- Python 3
- Flask
- Flask-Login
- Flask-SQLAlchemy
- Flask-Migrate
- SQLite
- Bootstrap 5
- Bootstrap Icons
- Chart.js
- ReportLab para gerar PDF
- Pytest para testes
- Android/Kotlin no app mobile

## Estrutura principal

```text
planet_patrimonio/
├── app.py                 # Aplicação Flask principal e rotas web
├── models.py              # Tabelas do banco de dados
├── api_blueprint.py       # API REST usada pelo app mobile
├── admin_blueprint.py     # Tela de auditoria
├── services.py            # Regras auxiliares do patrimônio
├── alerts_service.py      # Regras dos alertas operacionais
├── audit.py               # Registro automático de auditoria
├── decorators.py          # Proteção por permissões e perfis
├── templates/             # Telas HTML
├── static/css/            # Estilos do sistema
├── static/js/             # Scripts da interface
├── tests/                 # Testes automatizados
├── scripts/               # Backup, restore e smoke test
├── .env.example           # Exemplo de configuração
├── requirements.txt       # Dependências Python
└── wsgi.py                # Entrada para servidor de produção
```

O app Android fica em:

```text
../planet_patrimonio_android/
```

## Como rodar no computador

Entre na pasta do backend:

```powershell
cd "Sistema de Patrimonio\code\planet_patrimonio"
```

Crie um ambiente virtual:

```powershell
python -m venv .venv
.\.venv\Scripts\activate
```

Instale as dependências:

```powershell
pip install -r requirements.txt
```

Copie o arquivo de ambiente:

```powershell
copy .env.example .env
```

Edite o `.env` e configure pelo menos:

```env
SECRET_KEY=uma_chave_grande_e_segura
ADMIN_USERNAME=admin
ADMIN_PASSWORD=uma_senha_segura
ADMIN_EMAIL=admin@seudominio.com
```

Rode o sistema:

```powershell
python app.py
```

Abra no navegador:

```text
http://127.0.0.1:5000
```

## Como rodar os testes

```powershell
python -m pytest -q
```

Resultado esperado:

```text
17 passed
```

## Principais telas

- `/login`: entrada do sistema.
- `/dashboard`: resumo geral com indicadores e gráficos.
- `/ativos`: lista e filtros dos patrimônios.
- `/ativos/criar`: cadastro de ativo.
- `/transferencias`: controle de transferências.
- `/ordens-servico`: lista de ordens de serviço.
- `/ordens-servico/kanban`: quadro Kanban das OS.
- `/usuarios`: gestão de usuários.
- `/setores`: gestão de setores.
- `/busca-global`: busca geral.
- `/auditoria`: trilha de auditoria para super admin.

## API

Alguns endpoints disponíveis:

- `POST /api/v1/login`
- `POST /api/v1/refresh`
- `POST /api/v1/logout`
- `POST /api/v1/session-token`
- `GET /api/v1/health`
- `GET /api/v1/dashboard`
- `GET /api/v1/alertas`
- `GET /api/v1/ativos`
- `GET /api/v1/ativos/<id>`
- `GET /api/v1/ordens-servico`
- `GET /api/v1/ordens-servico/<id>`
- `GET /api/v1/ordens-servico/kanban`

## Segurança

O sistema já possui:

- Senhas com hash seguro.
- CSRF nos formulários web.
- Rate limit em login, recuperação de senha e endpoints sensíveis.
- Bloqueio temporário após tentativas erradas de login.
- Controle de permissões.
- Upload de imagem com validação de extensão, MIME e assinatura binária.
- Headers HTTP de segurança.
- Auditoria de ações.
- Tokens de API com refresh token.

Para produção, use:

- `FLASK_ENV=production`
- `FLASK_DEBUG=0`
- `SESSION_COOKIE_SECURE=1`
- HTTPS obrigatório
- `SECRET_KEY` forte
- senha inicial de admin forte
- backup automático do banco

## Aplicativo Android

O app Android fica na pasta:

```text
Sistema de Patrimonio/code/planet_patrimonio_android
```

Ele usa:

- WebView para abrir o sistema web.
- Menu nativo.
- Pull-to-refresh.
- Upload de imagem pela WebView.
- Telas nativas para ativos e ordens de serviço.
- API `/api/v1`.
- Cache local de alertas.

Para usar em produção, configure `APP_URL_RELEASE` com um domínio HTTPS real.

## Observação importante

O sistema está funcional e os testes do backend passaram, mas para entrega profissional vale revisar configurações de produção, documentação operacional, HTTPS, backup automático e instalação em servidor real.

