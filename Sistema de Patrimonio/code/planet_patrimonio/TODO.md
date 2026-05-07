# TODO - Sistema de Patrimonio (Atualizado)

## Status Geral (04/03/2026)

### Concluido
- [x] Permissoes diretas por usuario implementadas em `models.py` (`user_permissions`, `add_permission`, `remove_permission`, `has_permission`).
- [x] Rotas de gestao de permissoes/perfis ativas (`/permissoes`, `/perfis`).
- [x] Atribuicao/remocao de permissoes diretas ao usuario implementada.
- [x] Templates de administracao existentes (`templates/permissoes.html`, `templates/perfis.html`, `templates/usuarios.html`).
- [x] Decorators usando verificacao de permissao em runtime (`permission_required`).
- [x] Fluxo de login/recuperacao com CSRF e controle basico de tentativas invalidas.
- [x] Ajuste aplicado no redirecionamento de usuario autenticado para rota inicial por permissao (evita 403 para perfis sem dashboard).

### Validacoes recentes
- [x] Testes automatizados: `17 passed` (`pytest`).
- [x] Compilacao Python sem erros (`compileall`).
- [x] Smoke test de rotas de autenticacao (`/login`, `/esqueceu-senha`, `/recuperar-senha/<token>`).

## Pendencias Prioritarias

### 1. Recuperacao de senha (producao)
- [x] Integrar envio real de email (SMTP/provedor) em vez de exibir link no flash.
- [x] Criar testes de integracao para fluxo completo de recuperacao de senha.

### 2. Seguranca e robustez
- [x] Persistir bloqueio de tentativas de login (atualmente em memoria, perde ao reiniciar).
- [x] Adicionar limite de taxa para endpoints sensiveis (`/login`, `/esqueceu-senha`, APIs de autenticacao).

### 3. Qualidade
- [ ] Expandir cobertura de testes para permissoes diretas x permissoes por perfil (casos de regressao).
- [ ] Criar checklist de regressao manual para fluxos criticos (usuarios, ativos, ordens, transferencias).

## Backlog (Baixa prioridade)
- [ ] Revisar nomenclatura historica de permissoes para manter padrao unico (ex.: aliases antigos).
- [ ] Documentar matriz de permissoes por perfil no README tecnico.
