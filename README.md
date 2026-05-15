# Sistema de Patrimonio Planet Internet

Sistema completo para controle de patrimonio, setores, usuarios, transferencias de ativos, ordens de servico, auditoria, relatorios e acesso mobile.

## Visao geral

O projeto foi criado em duas partes principais:

- Backend web em Python/Flask, localizado em `Sistema de Patrimonio/code/planet_patrimonio`.
- Aplicativo Android em Kotlin, localizado em `Sistema de Patrimonio/code/planet_patrimonio_android`.

O backend concentra as regras de negocio, telas web, banco de dados, API REST, auditoria, seguranca, relatorios e rotinas operacionais. O Android consome o mesmo sistema por WebView e tambem usa endpoints da API para telas nativas de ativos, ordens de servico, alertas e inventario offline.

## Estrutura do repositorio

```text
.
├── .github/workflows/backend-ci.yml
├── README.md
└── Sistema de Patrimonio/
    └── code/
        ├── .gitignore
        ├── planet_patrimonio/
        │   ├── app.py
        │   ├── models.py
        │   ├── api_blueprint.py
        │   ├── admin_blueprint.py
        │   ├── audit.py
        │   ├── decorators.py
        │   ├── services.py
        │   ├── alerts_service.py
        │   ├── production.py
        │   ├── observability.py
        │   ├── routes/
        │   ├── templates/
        │   ├── static/
        │   ├── tests/
        │   ├── scripts/
        │   ├── docs/
        │   ├── requirements.txt
        │   └── wsgi.py
        └── planet_patrimonio_android/
            ├── app/
            ├── gradle/
            ├── build.gradle.kts
            ├── gradle.properties
            └── settings.gradle.kts
```

## Como o sistema foi criado

### 1. Base web

A aplicacao nasceu como um sistema Flask. O arquivo `app.py` inicializa o app, carrega variaveis de ambiente, configura banco, login, upload de imagens, seguranca HTTP, auditoria, rotas web e blueprints.

A interface web foi montada com templates HTML em `templates/`, estilos em `static/css/` e JavaScript em `static/js/`. O layout usa Bootstrap, Bootstrap Icons e Chart.js no dashboard.

### 2. Banco de dados e modelos

O arquivo `models.py` define as tabelas principais usando Flask-SQLAlchemy:

- `User`, `Role` e `Permission` para usuarios, perfis e permissoes.
- `Setor` para departamentos e responsaveis.
- `Categoria` e `Ativo` para classificacao e cadastro patrimonial.
- `AtivoImagem` e `AtivoHistorico` para fotos e historico de alteracoes.
- `AtivoTransferencia` para solicitacao, aprovacao e rejeicao de transferencias.
- `OrdemServico`, `OrdemServicoChecklist`, `OrdemServicoAnexo` e `OrdemServicoLaudo` para manutencao.
- `Log` para auditoria.
- `ApiRefreshToken`, `LoginAttemptState` e `RateLimitBucket` para seguranca de sessao e API.
- `AtivoInventario` para conferencias de inventario feitas pelo app.

Por padrao o sistema usa SQLite no desenvolvimento. Em producao pode usar PostgreSQL via `DATABASE_URL`.

### 3. Autenticacao e seguranca

O login usa Flask-Login e senhas com hash seguro. O sistema tambem possui:

- CSRF em formularios web.
- Bloqueio temporario apos tentativas de login invalidas.
- Rate limit para endpoints sensiveis.
- Recuperacao de senha por token temporario.
- Controle por perfis e permissoes.
- Upload de imagens com validacao de extensao, MIME e assinatura binaria.
- Headers de seguranca como `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` e CSP.
- Configuracao de HTTPS/cookies seguros em `production.py`.

### 4. Patrimonios e setores

Os ativos recebem numero automatico de patrimonio, categoria, setor, marca, modelo, dados fiscais, garantia, vida util, imagens e status. O sistema registra historico em alteracoes importantes, baixa de ativo, mudanca de setor e manutencao.

Setores podem ter um responsavel principal e responsaveis adicionais. Usuarios administradores tem visao global; usuarios responsaveis enxergam o escopo dos seus setores.

### 5. Transferencias

As transferencias permitem mover um ativo entre setores com solicitacao formal, motivo, assinatura de origem, foto opcional e confirmacao de destino. O fluxo registra aprovacao, rejeicao, usuario responsavel, data e historico no ativo.

### 6. Ordens de servico

As ordens de servico controlam manutencoes dos ativos. O fluxo inclui:

- Abertura com foto antes.
- Prioridade baixa, media, alta ou urgente.
- Status aberta, em andamento, aguardando peca, finalizada ou cancelada.
- SLA calculado pela prioridade.
- Tecnico responsavel.
- Kanban de acompanhamento.
- Checklist tecnico.
- Anexos.
- Laudo final em PDF.
- Foto depois obrigatoria ao finalizar.
- Reativacao automatica do ativo ao concluir ou cancelar a OS.

### 7. Dashboard, alertas e busca

O dashboard consolida indicadores de ativos, ordens de servico, transferencias e alertas operacionais. O sistema destaca OS urgentes, OS atrasadas pelo SLA e transferencias sem confirmacao.

A busca global permite localizar informacoes do sistema em um unico ponto, incluindo ativos e ordens relacionadas.

### 8. Relatorios

As rotas em `routes/reports.py` geram PDFs para:

- Relatorio de ativos.
- Inventario patrimonial.
- Ordens de servico.
- Transferencias.

Tambem existem exportacoes CSV e laudos tecnicos em PDF para OS.

### 9. API REST

A API fica em `api_blueprint.py` e atende o app Android e integracoes. Ela oferece:

- Autenticacao por token e refresh token.
- Logout e emissao de token de sessao.
- Healthcheck.
- Dados do dashboard.
- Listagem e detalhe de ativos.
- Listagem, detalhe e kanban de ordens de servico.
- Alertas operacionais.
- Sincronizacao de inventario offline.

Principais endpoints:

```text
POST /api/v1/login
POST /api/v1/refresh
POST /api/v1/logout
POST /api/v1/session-token
GET  /api/v1/health
GET  /api/v1/dashboard
GET  /api/v1/alertas
GET  /api/v1/ativos
GET  /api/v1/ativos/<id>
GET  /api/v1/ordens-servico
GET  /api/v1/ordens-servico/<id>
GET  /api/v1/ordens-servico/kanban
POST /api/v1/inventario-sync
```

### 10. Auditoria e operacao

O modulo `audit.py` registra acoes importantes. A tela administrativa de auditoria fica em `admin_blueprint.py`.

As rotas operacionais em `routes/ops.py` incluem:

- `/healthz` para checar banco e servico.
- `/ops/metrics` para metricas basicas de requisicoes.

Os scripts em `scripts/` ajudam com backup, restore, smoke test e verificacao de entrega.

### 11. Aplicativo Android

O app Android usa Kotlin e Gradle. Ele foi criado para acessar o sistema sem duplicar regras de negocio. As principais partes sao:

- `MainActivity.kt`: WebView principal, menu, URL configuravel, upload de imagem, pull-to-refresh, abertura no navegador e logout.
- Repositorios em `data/`: consumo da API para ativos, ordens e alertas.
- `ApiHttpClient.kt` e `AuthSessionStore.kt`: sessao, cookies, tokens e refresh.
- Telas em `ui/`: listas e detalhes nativos de ativos e ordens, alertas e inventario offline.
- Recursos em `res/`: layouts, menus, icones, temas, cores e configuracoes de rede.

No debug, o app pode usar HTTP local. Em release, a URL precisa ser HTTPS.

## Funcionalidades principais

- Login, logout e recuperacao de senha.
- Usuarios, perfis e permissoes.
- Setores com responsaveis.
- Cadastro completo de ativos.
- Fotos de patrimonio.
- Historico de alteracoes.
- Transferencias com aprovacao.
- Baixa de ativos.
- Ordens de servico com SLA, checklist, anexos, laudo e fotos.
- Kanban de OS.
- Dashboard com indicadores e alertas.
- Busca global.
- Auditoria.
- Relatorios PDF e CSV.
- API REST versionada.
- App Android com WebView, telas nativas, alertas e inventario offline.
- Backups e scripts de pre-entrega.
- CI do backend no GitHub Actions.

## Como rodar o backend

```powershell
cd "Sistema de Patrimonio\code\planet_patrimonio"
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python app.py
```

Abra:

```text
http://127.0.0.1:5000
```

Configure no `.env` pelo menos:

```env
SECRET_KEY=uma_chave_grande_e_segura
ADMIN_USERNAME=admin
ADMIN_PASSWORD=uma_senha_longa_unica_com_simbolos
ADMIN_EMAIL=admin@seudominio.com
```

## Como rodar os testes

```powershell
cd "Sistema de Patrimonio\code\planet_patrimonio"
python -m pytest tests -q
```

Verificacao completa de entrega:

```powershell
.\scripts\pre_delivery.ps1
```

Somente backend:

```powershell
.\scripts\pre_delivery.ps1 -SkipAndroid
```

## Como rodar o Android

1. Suba o backend Flask.
2. Abra `Sistema de Patrimonio/code/planet_patrimonio_android` no Android Studio.
3. Ajuste `APP_URL_DEBUG` e `APP_URL_RELEASE` em `gradle.properties`.
4. Rode o build `debug` para ambiente local ou `release` para producao HTTPS.

## Producao

Consulte `Sistema de Patrimonio/code/planet_patrimonio/docs/DEPLOY.md`.

Em producao, use:

- `FLASK_ENV=production`
- `FLASK_DEBUG=0`
- `SECRET_KEY` forte
- `SESSION_COOKIE_SECURE=1`
- `APP_BASE_URL=https://seu-dominio`
- `FORCE_HTTPS=1`
- HTTPS no proxy reverso
- PostgreSQL quando o volume crescer
- Backup automatico

## Arquivos que nao devem ir para commit

O repositorio ignora arquivos de runtime e ambiente local:

- Bancos locais (`*.db`, `*.sqlite`, `instance/`).
- Logs (`*.log`).
- Cookies locais (`cookies.txt`).
- Ambientes virtuais (`.venv/`, `venv/`).
- Builds Android/Gradle (`build/`, `.gradle/`).
- SDK Android local (`android-sdk/`).
- `local.properties`.
- Uploads gerados em runtime.
