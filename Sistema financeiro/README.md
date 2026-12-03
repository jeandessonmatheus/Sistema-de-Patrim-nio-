# Finança+

Aplicativo local-first de finanças pessoais, com interface React, API Node/Express e banco SQLite. Valores monetários são armazenados em centavos para evitar erros de arredondamento.

## Executar localmente

Requisitos: Node.js 20.19+ (ou 22.12+) e npm.

```powershell
npm install
npm run dev
```

Abra `http://localhost:5173` e crie uma conta. A interface Vite encaminha `/api` para o servidor Node na porta 3001. Os dados ficam em `data/financa-mais.sqlite`; esse diretório não entra no Git.

Para compilar e servir a versão de produção:

```powershell
npm run build
$env:NODE_ENV = 'production'
npm start
```

O servidor usa a porta `3001` por padrão e aceita `PORT` e `FINANCA_DB` como variáveis de ambiente. Em produção, configure HTTPS e proteja o arquivo SQLite e seus backups no host.

## O que está implementado

- Cadastro, login, logout, atualização e exclusão de conta; senhas derivadas com scrypt e sessões aleatórias armazenadas como hash em cookie HTTP-only.
- Isolamento por `user_id` em consultas e operações da API.
- Dashboard, intervalos de data, receitas, despesas, transferências, contas, categorias, cartões, faturas, orçamentos, metas, agenda e relatórios.
- Parcelas divididas em centavos com ajuste de resto na última parcela. Recorrências geram as ocorrências dos próximos 12 períodos como lançamentos pendentes; excluir uma ocorrência da série exclui o grupo.
- Compras no cartão são despesas. O pagamento da fatura reduz uma conta e permanece separado das despesas, evitando duplicidade. Faturas são agrupadas pelo mês da compra.
- Importação manual de CSV e OFX, com deduplicação por data, tipo, descrição e valor; exportação CSV, Excel `.xlsx`, backup JSON e impressão para PDF.
- Assistente de regras determinísticas que calcula respostas a partir dos lançamentos do perfil.
- Tema claro/escuro e navegação adaptada a telas pequenas.

## Limites atuais

- Não há conexão bancária, sincronização, notificações push, anexos ou integração com um modelo de IA. A importação exige que o usuário forneça o arquivo.
- O assistente usa regras locais, sem linguagem generativa. A previsão extrapola o ritmo de despesas pagas e os lançamentos pendentes existentes; não é uma previsão bancária.
- As recorrências criam um horizonte de 12 períodos, que precisa ser renovado depois. Alertas de orçamento aparecem como indicadores na tela.
- A importação não classifica automaticamente cada linha: os lançamentos importados começam sem categoria e podem ser editados depois.
- Relatórios PDF usam a impressão do navegador. O backup JSON é para consulta/restauração manual; ainda não existe fluxo de restauração pela interface.
- O SQLite não cifra o arquivo em repouso. Em hospedagem compartilhada, configure controles de acesso, backups e retenção adequados para o ambiente.

## Verificações

```powershell
npm test
npm run build
npm audit
```

Os testes cobrem cálculos de saldo, transferências, compras e pagamento de cartão, parcelas, recorrência, orçamento, metas, exportação XLSX e isolamento de dados entre contas.

Veja também [PRIVACIDADE.md](PRIVACIDADE.md) para o resumo dos dados tratados.
