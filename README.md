# Trustwide Bank

A full-stack digital banking prototype built with **Python, Flask and SQLite**: customer accounts, payments, international transfers, live market data, support chat and an admin back office.

> ⚠️ **Prototype for learning and demonstration.** Trustwide Bank is not authorised by the PRA or FCA and does not provide real banking services. No real money moves.

## Features

**Customers**
- Sign up with email and mobile; passwords stored as secure hashes
- Dashboard with balance, sort code, account number, **IBAN** and **SWIFT/BIC**
- UK payments between customers, with balance checks done safely inside the database
- **International transfers** to 18 countries with country-specific checks (IBAN checksum, US routing number, Nigerian NUBAN, Indian IFSC, Australian BSB) and live exchange rates
- Savings pots, money requests, card freeze, CSV statement download
- Product pages and applications (savings, loan, credit card, business account)
- Live crypto and stock prices with charts, business and crypto news
- Support chat with the bank team
- Light and dark mode, works on phones

**Admin (bank staff)**
- Overview of customers, total balances and items waiting for review
- Approve or decline applications; complete or return international transfers
- Reply to customer chats in an inbox
- Email (Gmail) and SMS (Twilio) notifications with a full outbox log
- Demo tool to adjust balances, with every change logged

**Security**
- CSRF tokens on every form and API call
- Hashed passwords, HTTP-only and SameSite session cookies
- Parameterised SQL queries (no SQL injection)
- Chat and user text rendered as plain text (no script injection)

## Tech stack

Flask · SQLite · Jinja2 · vanilla JavaScript · CSS · Gunicorn · CoinGecko, Stooq, ExchangeRate-API and RSS feeds for live data

## Run it locally

```bash
python -m venv venv
venv\Scripts\activate        # Windows (macOS/Linux: source venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env         # then fill in your own values
python app.py
```

Open http://127.0.0.1:5000. The account whose email matches `ADMIN_EMAIL` in `.env` can open the admin pages.

## Limitations

- SQLite is fine for a demo but a real bank would use a managed database with backups and audit trails
- Transfers are simulated: real payments need scheme membership (Faster Payments, SWIFT) or a licensed payment partner
- Chat uses polling every few seconds instead of WebSockets
- Account checks catch typing mistakes but can't confirm who owns an account (no Confirmation of Payee)
- No automated test suite in the repository yet

## Author

David Ugbaja · MSc Artificial Intelligence, University of Bedfordshire · GitHub: [DavidICON281](https://github.com/DavidICON281)
