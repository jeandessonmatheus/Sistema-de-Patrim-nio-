# Privacidade no Finança+

Este documento descreve o comportamento técnico desta versão. O responsável por operar uma instalação hospedada deve revisar e completar as informações de controlador, contato, retenção e bases legais antes de oferecê-la ao público.

## Dados usados

O aplicativo guarda nome, e-mail e hash de senha para criar a conta. Também guarda os registros que a pessoa cadastra: contas, categorias, movimentações, cartões, metas, orçamentos e aportes. Sessões são armazenadas usando o hash do token; o navegador recebe um cookie HTTP-only.

## Onde ficam

Por padrão, os dados ficam no arquivo `data/financa-mais.sqlite` na máquina que executa o servidor. Uma instalação externa pode escolher outro caminho por `FINANCA_DB`. O arquivo SQLite não é cifrado por esta aplicação. Quem opera o servidor deve controlar o acesso ao disco e aos backups.

## Uso e compartilhamento

Os dados são usados para mostrar saldos, relatórios e respostas determinísticas do assistente. Esta versão não consulta bancos, não envia dados financeiros a provedores de IA e não inclui integração bancária. Arquivos de extrato só são processados após a seleção explícita da pessoa.

## Acesso, exportação e exclusão

As consultas e gravações da API são vinculadas ao usuário autenticado. A área Configurações permite baixar um backup JSON ou exportar transações em CSV e Excel. Também é possível excluir a conta mediante confirmação da senha; essa ação remove os registros associados do banco desta instalação.

## Segurança da implantação

Use HTTPS, mantenha o host e o sistema atualizados, limite acesso ao arquivo SQLite, faça backups protegidos e defina um prazo de retenção. O cookie de sessão usa `Secure` quando `NODE_ENV=production`. A adequação jurídica à LGPD depende também das práticas e informações do operador do serviço.
