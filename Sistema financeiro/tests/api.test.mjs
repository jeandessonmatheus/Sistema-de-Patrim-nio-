import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, rm } from 'node:fs/promises';
import { once } from 'node:events';
import os from 'node:os';
import path from 'node:path';

test('API mantém os dados isolados e calcula transferências, cartão, parcelas e recorrência', async (t) => {
  const folder=await mkdtemp(path.join(os.tmpdir(),'financa-mais-'));
  const port=39000+Math.floor(Math.random()*10000), base=`http://127.0.0.1:${port}`;
  const child=spawn(process.execPath,['server/index.mjs'],{cwd:process.cwd(),env:{...process.env,PORT:String(port),FINANCA_DB:path.join(folder,'test.sqlite'),NODE_ENV:'test'},stdio:'ignore'});
  t.after(async()=>{if(child.exitCode===null&&child.signalCode===null){const exited=once(child,'exit');child.kill();await Promise.race([exited,new Promise((resolve)=>setTimeout(resolve,1500))]);}await rm(folder,{recursive:true,force:true});});
  let ready=false;
  for(let i=0;i<80;i++){try{const r=await fetch(`${base}/api/auth/session`);if(r.status===401){ready=true;break;}}catch{}await new Promise((resolve)=>setTimeout(resolve,125));}
  assert.equal(ready,true,'API iniciou dentro do prazo');
  const csrf=await fetch(`${base}/api/auth/signup`,{method:'POST',headers:{'content-type':'application/json',origin:'https://evil.example'},body:JSON.stringify({name:'Acesso externo',email:`csrf-${port}@example.test`,password:'senha-segura-123'})});
  assert.equal(csrf.status,403,'origens diferentes não podem enviar operações com a sessão');
  async function request(pathname,{cookie,method='GET',body}={}){
    const response=await fetch(`${base}${pathname}`,{method,headers:{...(cookie?{cookie}:{}),...(body?{'content-type':'application/json'}:{})},body:body?JSON.stringify(body):undefined});
    return {response,data:await response.json()};
  }
  async function signup(name,email){const {response,data}=await request('/api/auth/signup',{method:'POST',body:{name,email,password:'senha-segura-123'}});assert.equal(response.status,201);return {cookie:response.headers.get('set-cookie').split(';')[0],user:data.user};}
  const first=await signup('Joana Silva',`joana-${port}@example.test`);
  let {data:accounts}=await request('/api/accounts',{cookie:first.cookie});
  assert.equal(accounts.length,1);
  const main=accounts[0];
  let created=await request('/api/accounts',{cookie:first.cookie,method:'POST',body:{name:'Poupança',kind:'savings',opening_balance:0}});
  assert.equal(created.response.status,201);const savings=created.data.id;
  const categories=(await request('/api/categories',{cookie:first.cookie})).data;
  const food=categories.find((x)=>x.name==='Alimentação');
  const parts=new Intl.DateTimeFormat('en-CA',{timeZone:'America/Bahia',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date());
  const dateParts=Object.fromEntries(parts.map((x)=>[x.type,x.value]));const day=`${dateParts.year}-${dateParts.month}-${dateParts.day}`;
  const post=(body)=>request('/api/transactions',{cookie:first.cookie,method:'POST',body:{date:day,status:'paid',...body}});
  const salary=await post({type:'income',description:'Salário',amount:100000,category_id:categories.find((x)=>x.name==='Salário').id,account_id:main.id});
  assert.equal(salary.response.status,201);
  assert.equal((await post({type:'expense',description:'Mercado',amount:5000,category_id:food.id,account_id:main.id})).response.status,201);
  const transfer=await post({type:'transfer',description:'Reserva',amount:10000,from_account_id:main.id,to_account_id:savings});
  assert.equal(transfer.response.status,201);
  let overview=(await request('/api/overview',{cookie:first.cookie})).data;
  assert.equal(overview.income,100000);assert.equal(overview.expenses,5000);assert.equal(overview.balance,95000);

  const card=(await request('/api/cards',{cookie:first.cookie,method:'POST',body:{name:'Pessoal',brand:'Visa',last_four:'1234',limit_amount:50000,closing_day:20,due_day:5}})).data;
  assert.equal((await post({type:'expense',description:'Compra no crédito',amount:10000,category_id:food.id,card_id:card.id})).response.status,201);
  assert.equal((await request('/api/cards',{cookie:first.cookie})).data[0].current_invoice,10000);
  assert.equal((await request(`/api/cards/${card.id}/pay`,{cookie:first.cookie,method:'POST',body:{amount:12000,account_id:main.id,date:day}})).response.status,400,'pagamento acima da fatura é recusado');
  assert.equal((await request(`/api/cards/${card.id}/pay`,{cookie:first.cookie,method:'POST',body:{amount:10000,account_id:main.id,date:day}})).response.status,201);
  overview=(await request('/api/overview',{cookie:first.cookie})).data;
  assert.equal(overview.expenses,15000,'pagamento não duplica compras como despesa');
  assert.equal(overview.balance,85000,'pagamento da fatura reduz o saldo da conta');
  assert.equal((await request('/api/cards',{cookie:first.cookie})).data[0].current_invoice,0);

  const budget=await request('/api/budgets',{cookie:first.cookie,method:'PUT',body:{category_id:food.id,amount:20000,month:day.slice(0,7)}});
  assert.equal(budget.response.status,200);
  assert.equal((await request(`/api/budgets?month=${day.slice(0,7)}`,{cookie:first.cookie})).data[0].spent,15000);
  const goal=await request('/api/goals',{cookie:first.cookie,method:'POST',body:{name:'Reserva',target_amount:50000,due_date:day}});
  assert.equal(goal.response.status,201);
  assert.equal((await request(`/api/goals/${goal.data.id}/contributions`,{cookie:first.cookie,method:'POST',body:{amount:2500,date:day,note:'Aporte inicial'}})).response.status,201);
  assert.equal((await request('/api/goals',{cookie:first.cookie})).data[0].saved_amount,2500);
  const xlsx=await fetch(`${base}/api/export.xlsx`,{headers:{cookie:first.cookie}});
  assert.equal(xlsx.status,200);assert.match(xlsx.headers.get('content-type'),/spreadsheetml\.sheet/);
  const spreadsheet=new Uint8Array(await xlsx.arrayBuffer());assert.equal(spreadsheet[0],0x50);assert.equal(spreadsheet[1],0x4b,'arquivo XLSX é um pacote ZIP válido');

  await post({type:'expense',description:'Geladeira parcelada',amount:10001,category_id:food.id,account_id:main.id,installment_total:3});
  const rows=(await request('/api/transactions',{cookie:first.cookie})).data;
  const installments=rows.filter((x)=>x.description.startsWith('Geladeira parcelada'));
  assert.equal(installments.length,3);assert.equal(installments.reduce((a,x)=>a+x.amount,0),10001);
  assert.deepEqual(installments.map((x)=>x.status).sort(),['paid','pending','pending']);
  assert.equal((await request(`/api/transactions/${installments[0].id}`,{cookie:first.cookie,method:'DELETE'})).response.status,200);
  assert.equal((await request('/api/transactions',{cookie:first.cookie})).data.filter((x)=>x.description.startsWith('Geladeira parcelada')).length,0,'exclusão remove a série inteira');
  await post({type:'income',description:'Aula recorrente',amount:2500,account_id:main.id,recurrence:'monthly'});
  assert.equal((await request('/api/transactions',{cookie:first.cookie,search:'Aula recorrente'})).data.filter((x)=>x.description==='Aula recorrente').length,12);
  const duplicate=await request(`/api/transactions/${salary.data.id}/duplicate`,{cookie:first.cookie,method:'POST'});
  assert.equal(duplicate.response.status,201);
  assert.equal((await request('/api/transactions',{cookie:first.cookie})).data.find((x)=>x.id===duplicate.data.id).status,'pending','duplicação exige revisão antes de afetar o saldo');

  const imported=[{date:day,type:'expense',amount:777,description:'Extrato teste'}];
  assert.deepEqual((await request('/api/import',{cookie:first.cookie,method:'POST',body:{rows:imported}})).data,{imported:1,duplicates:0,invalid:0});
  assert.deepEqual((await request('/api/import',{cookie:first.cookie,method:'POST',body:{rows:imported}})).data,{imported:0,duplicates:1,invalid:0});

  const second=await signup('Pedro Lima',`pedro-${port}@example.test`);
  const secondAccounts=(await request('/api/accounts',{cookie:second.cookie})).data;
  assert.equal(secondAccounts.length,1);assert.equal(secondAccounts[0].balance,0);
  const unauthorized=await request('/api/transactions',{cookie:second.cookie,method:'POST',body:{type:'expense',description:'Acesso indevido',amount:1,date:day,status:'paid',account_id:main.id}});
  assert.equal(unauthorized.response.status,400);
  assert.equal((await request('/api/transactions',{cookie:second.cookie})).data.length,0);
  assert.equal((await request('/api/profile/password',{cookie:first.cookie,method:'PATCH',body:{current_password:'incorreta',new_password:'outra-senha-456'}})).response.status,401);
  const changedPassword=await request('/api/profile/password',{cookie:first.cookie,method:'PATCH',body:{current_password:'senha-segura-123',new_password:'outra-senha-456'}});
  assert.equal(changedPassword.response.status,200);
  const newCookie=changedPassword.response.headers.get('set-cookie').split(';')[0];
  assert.equal((await request('/api/auth/session',{cookie:first.cookie})).response.status,401,'alterar senha encerra sessões antigas');
  const deleted=await request('/api/profile',{cookie:newCookie,method:'DELETE',body:{password:'outra-senha-456'}});
  assert.equal(deleted.response.status,200,'exclusão autenticada da conta remove o perfil');
  assert.equal((await request('/api/accounts',{cookie:second.cookie})).response.status,200,'a exclusão não afeta outros usuários');
});
