# Broker cost assumptions

The application now estimates NSE cash-equity delivery and intraday round-trip charges for Zerodha and Groww. Broker selection is per estimate; it does not connect to either broker and never places orders.

- Zerodha: equity delivery brokerage is zero; equity intraday brokerage is 0.03% or ₹20 per executed order, whichever is lower.
- Groww: equity brokerage is ₹20 or 0.1% per executed order, whichever is lower, subject to a ₹5 minimum as stated on its current pricing page.
- Statutory charges (STT, stamp duty, exchange, SEBI, GST) are modeled separately.
- Delivery DP charge is an input because it can vary by broker/account and is charged on sell debit. Pass the amount shown in your contract note / current broker tariff.
- Estimates exclude slippage, market impact, penalties and AMC. Verify the latest tariff before use.

Official tariff references:
- https://zerodha.com/charges/
- https://groww.in/pricing
