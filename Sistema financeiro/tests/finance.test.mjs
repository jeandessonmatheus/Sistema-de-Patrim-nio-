import test from 'node:test';
import assert from 'node:assert/strict';
import { accountBalances, summarizeTransactions, monthRange, forecastClosingBalance } from '../server/finance.mjs';

test('saldo conta somente movimentações pagas e preserva as transferências entre contas', () => {
  const accounts = [{id:'a',opening_balance:25000},{id:'b',opening_balance:0}];
  const transactions = [
    {account_id:'a',type:'income',status:'paid',amount:100000},
    {account_id:'a',type:'expense',status:'paid',amount:12000},
    {account_id:'a',type:'expense',status:'pending',amount:9000},
    {account_id:'a',type:'transfer_out',status:'paid',amount:15000},
    {account_id:'b',type:'transfer_in',status:'paid',amount:15000},
    {account_id:'a',type:'card_payment',status:'paid',amount:8000},
  ];
  const balances=accountBalances(accounts,transactions);
  assert.equal(balances.get('a'),90000);
  assert.equal(balances.get('b'),15000);
  assert.equal([...balances.values()].reduce((a,b)=>a+b,0),105000);
});

test('transferências não viram receita ou despesa no resumo financeiro', () => {
  const summary=summarizeTransactions([
    {type:'income',status:'paid',amount:50000},
    {type:'expense',status:'paid',amount:12000},
    {type:'income',status:'pending',amount:7000},
    {type:'expense',status:'pending',amount:3000},
    {type:'transfer_in',status:'paid',amount:90000},
    {type:'transfer_out',status:'paid',amount:90000},
  ]);
  assert.deepEqual(summary,{income:50000,expenses:12000,expectedIncome:7000,expectedExpenses:3000});
});

test('intervalo mensal e previsão usam o ritmo informado sem exceder a aritmética em centavos', () => {
  assert.deepEqual(monthRange(new Date(2026,0,15)),{start:'2026-01-01',end:'2026-01-31'});
  assert.equal(forecastClosingBalance(100000,20000,5000,10,20,40000),95000);
});
