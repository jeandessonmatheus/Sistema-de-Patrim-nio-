export function accountBalances(accounts, transactions) {
  const result = new Map(accounts.map((account) => [account.id, Number(account.opening_balance || 0)]));
  for (const item of transactions) {
    if (!item.account_id || !result.has(item.account_id) || item.status === 'void') continue;
    const amount = Number(item.amount);
    if (item.type === 'income' && item.status === 'paid') result.set(item.account_id, result.get(item.account_id) + amount);
    if ((item.type === 'expense' || item.type === 'card_payment') && item.status === 'paid') result.set(item.account_id, result.get(item.account_id) - amount);
    if (item.type === 'transfer_in') result.set(item.account_id, result.get(item.account_id) + amount);
    if (item.type === 'transfer_out') result.set(item.account_id, result.get(item.account_id) - amount);
  }
  return result;
}

export function summarizeTransactions(rows) {
  return rows.reduce((totals, item) => {
    const amount = Number(item.amount);
    if (item.type === 'income' && item.status === 'paid') totals.income += amount;
    if (item.type === 'expense' && item.status === 'paid') totals.expenses += amount;
    if (item.type === 'income' && item.status === 'pending') totals.expectedIncome += amount;
    if (item.type === 'expense' && item.status === 'pending') totals.expectedExpenses += amount;
    return totals;
  }, { income: 0, expenses: 0, expectedIncome: 0, expectedExpenses: 0 });
}

function bahiaDate() {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Bahia', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date());
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return new Date(Number(values.year), Number(values.month) - 1, Number(values.day), 12);
}

export function monthRange(date = bahiaDate()) {
  const year = date.getFullYear();
  const month = date.getMonth();
  const start = new Date(year, month, 1);
  const end = new Date(year, month + 1, 0);
  const iso = (value) => `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
  return { start: iso(start), end: iso(end) };
}

export function forecastClosingBalance(balance, expectedIncome, expectedExpenses, daysRemaining, daysElapsed, expensesSoFar) {
  const projectedDailySpend = daysElapsed > 0 ? expensesSoFar / daysElapsed : 0;
  return Math.round(balance + expectedIncome - expectedExpenses - projectedDailySpend * daysRemaining);
}
