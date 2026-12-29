# Practice a trading day and close the books

Use a new private test company with 13% VAT and an empty ledger. Use today’s date, bank 1010 and NPR throughout. Prices exclude VAT. Never lock a real period as part of this exercise.

Create one supplier, one customer and a taxable stock item called Paper. Set the unit to pcs, the price to 100 and the customer's credit limit to 600. Use the Main warehouse.

| Step | Entry | Expected result in NPR |
| --- | --- | --- |
| 1 | Deposit owner capital of 2,000 in the bank | Bank 2,000 |
| 2 | Buy 10 units at 40 on credit | Inventory 400, input VAT 52, payable 452 |
| 3 | Pay the supplier 452 | Payable zero, bank 1,548 |
| 4 | Sell 6 units at 100 on credit. As owner, enter a reason and approve this invoice | Invoice 678, output VAT 78, credit exception 78 |
| 5 | Record a receipt for 200 | Receivable 478 |
| 6 | Open the invoice and issue a credit note for one resalable returned unit | Receivable 365, inventory 200, output VAT 65 |
| 7 | Collect the remaining 365 | Receivable zero, bank 2,113 |
| 8 | Pay rent of 50 from the bank, without VAT | Bank 2,063 |
| 9 | Settle VAT with 52 of input credit and 13 from the bank | Both VAT ledgers zero, bank 2,050 |

In **Period review → Tax**, compare [trial.csv](trial.csv) and [controls.csv](controls.csv) for the trading date. The trial balance contains closing amounts. The controls file contains period activity, including VAT charged before settlement. Expect six nonzero ledger balances, thirteen controls and zero differences.

Check five remaining units worth NPR 200 and profit of NPR 250 from sales of 500 less cost of sales of 200 and rent of 50. Total assets of 2,250 equal capital of 2,000 plus profit of 250. Confirm that the permanent credit limit remains 600.

Only in this disposable company, lock through the trading day. Confirm that a further invoice dated that day is blocked and the comparison still matches. The automated version runs with `python manage.py test books.tests.PostingTests.test_trade_through_close`.
