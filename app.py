"""Trustwide Bank - a banking web app prototype built with Flask and SQLite."""

import csv
import io
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime
from functools import wraps

from dotenv import load_dotenv
from flask import (Flask, Response, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import intl
from markets import get_markets
from news import get_news
from notifications import notify

load_dotenv()  # read passwords and settings from the .env file

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,   # page scripts can't read the login cookie
    SESSION_COOKIE_SAMESITE="Lax",  # other websites can't send the cookie with their forms
    SESSION_COOKIE_SECURE=os.environ.get("RENDER") == "true",  # HTTPS-only cookie when hosted on Render
)
DATABASE = os.path.join(os.path.dirname(__file__), "bank.db")
STARTING_BALANCE_PENCE = 100000  # £1,000 preview money for every new account
SORT_CODE = "99-41-07"  # made-up sort code for this prototype

# Products people can view and apply for
PRODUCTS = {
    "savings": {"name": "Easy Access Saver", "tag": "Savings", "photo": "1758691031582-0ce1b43749e7",
                "summary": "Put money aside and take it out whenever you need it.",
                "points": ["Open in minutes", "Withdraw any time", "Use savings pots for goals"],
                "ask_amount": "How much do you plan to save each month?"},
    "loan": {"name": "Personal Loan", "tag": "Borrowing", "photo": "1741156386380-0236c72eb6f9",
             "summary": "Borrow £1,000 to £50,000 for a car, home improvements or a big purchase.",
             "points": ["Fixed monthly payments", "1 to 10 years", "Decision by our team"],
             "ask_amount": "How much would you like to borrow?"},
    "credit-card": {"name": "Credit Card", "tag": "Cards", "photo": "1758519289714-519a9d9b96e3",
                    "summary": "Spread the cost of purchases and build your credit history.",
                    "points": ["Contactless payments", "Freeze it in the app", "Clear monthly statement"],
                    "ask_amount": "What credit limit would you like?"},
    "business": {"name": "Business Account", "tag": "Business", "photo": "1758874383904-c3c409aeb32d",
                 "summary": "A simple account for sole traders and small businesses.",
                 "points": ["Separate business money", "Send and receive payments", "Download statements"],
                 "ask_amount": "Roughly how much does your business take each month?"},
}


# ---------- Database ----------

def get_db():
    """Open one database connection per request and reuse it."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row  # rows behave like dictionaries
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create the tables, and add any new columns to an older database."""
    db = sqlite3.connect(DATABASE)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            balance_pence INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER,
            receiver_id INTEGER NOT NULL,
            amount_pence INTEGER NOT NULL,
            note TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS pots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            target_pence INTEGER NOT NULL,
            balance_pence INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS money_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            requester_id INTEGER NOT NULL,
            payer_id INTEGER NOT NULL,
            amount_pence INTEGER NOT NULL,
            note TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product TEXT NOT NULL,
            amount_pence INTEGER,
            details TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS intl_transfers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            country TEXT NOT NULL,
            currency TEXT NOT NULL,
            recipient_name TEXT NOT NULL,
            details TEXT NOT NULL,
            amount_pence INTEGER NOT NULL,
            fee_pence INTEGER NOT NULL,
            rate REAL NOT NULL,
            amount_foreign REAL NOT NULL,
            reference TEXT,
            status TEXT NOT NULL DEFAULT 'processing',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS adjustments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            admin_id INTEGER NOT NULL,
            amount_pence INTEGER NOT NULL,
            reason TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            sender TEXT NOT NULL,
            body TEXT NOT NULL,
            seen_by_admin INTEGER NOT NULL DEFAULT 0,
            seen_by_user INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            channel TEXT NOT NULL,
            recipient TEXT,
            subject TEXT,
            body TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
    """)
    # Columns added after the first version: add them if an older bank.db is missing them
    existing = {row[1] for row in db.execute("PRAGMA table_info(users)")}
    for column, definition in [("phone", "TEXT"), ("card_frozen", "INTEGER NOT NULL DEFAULT 0"),
                               ("created_at", "TEXT")]:
        if column not in existing:
            db.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
    if "counterparty" not in {row[1] for row in db.execute("PRAGMA table_info(adjustments)")}:
        db.execute("ALTER TABLE adjustments ADD COLUMN counterparty TEXT")
    db.commit()
    db.close()


# ---------- Security helpers ----------

@app.before_request
def check_csrf():
    """Reject form posts that don't carry this visitor's secret token (stops cross-site form attacks)."""
    if request.method == "POST":
        token = session.get("csrf_token")
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not token or token != sent:
            abort(400, "Your form expired. Go back, refresh the page and try again.")


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


def login_required(view):
    """Send the visitor to the login page if they are not logged in."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    """Only let admin users open this page."""
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not is_admin(current_user()):
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def is_admin(user):
    """Admins are the email set as ADMIN_EMAIL in .env, or the first account if none is set."""
    admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    return user["email"] == admin_email if admin_email else user["id"] == 1


def current_user():
    return get_db().execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()


def find_user_by_email(email):
    return get_db().execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()


# ---------- Formatting helpers ----------

@app.template_filter("money")
def money(pence):
    """Show pence as pounds, e.g. 123456 -> £1,234.56"""
    return f"£{(pence or 0) / 100:,.2f}"


@app.template_filter("fromjson")
def fromjson(text):
    """Turn saved JSON text back into a dictionary inside a template."""
    return json.loads(text or "{}")


@app.template_filter("initials")
def initials(name):
    """'Amy Lee' -> 'AL' (used for the round avatar circles)."""
    parts = (name or "?").split()
    return "".join(p[0] for p in parts[:2]).upper()


@app.template_filter("nice_date")
def nice_date(timestamp):
    """'2026-12-20 15:12:00' -> '20 Dec 2026'"""
    return datetime.strptime(timestamp[:10], "%Y-%m-%d").strftime("%d %b %Y")


@app.template_filter("groupby_date")
def groupby_date(rows):
    """Group transactions by day: [('Today', [...]), ('18 Dec 2026', [...])]"""
    today = datetime.now().strftime("%d %b %Y")
    groups = {}
    for row in rows:
        label = nice_date(row["created_at"])
        groups.setdefault("Today" if label == today else label, []).append(row)
    return list(groups.items())


@app.context_processor
def inject_globals():
    """Values every template can use."""
    user = current_user() if "user_id" in session else None
    admin = bool(user and is_admin(user))
    unread = 0
    if user:
        if admin:
            sql = "SELECT COUNT(*) FROM chat_messages WHERE sender = 'customer' AND seen_by_admin = 0"
            unread = get_db().execute(sql).fetchone()[0]
        else:
            sql = "SELECT COUNT(*) FROM chat_messages WHERE user_id = ? AND sender = 'admin' AND seen_by_user = 0"
            unread = get_db().execute(sql, (user["id"],)).fetchone()[0]
    return {
        "now_label": datetime.now().strftime("%A %d %B %Y"),
        "csrf_token": csrf_token,
        "is_admin_user": admin,
        "chat_unread": unread,
        "products": PRODUCTS,
    }


def account_details(user_id):
    """Sort code, 8-digit account number, IBAN and BIC for a customer (prototype values)."""
    account_number = str((user_id * 48271) % 90000000 + 10000000)
    iban = intl.make_iban(SORT_CODE, account_number)
    return {"sort_code": SORT_CODE, "account_number": account_number,
            "iban": iban, "iban_display": intl.format_iban(iban), "bic": intl.BANK_BIC}


def to_pence(text):
    """Turn a typed amount like '12.50' into 1250. Returns None if invalid."""
    try:
        pence = round(float(text) * 100)
    except (TypeError, ValueError):
        return None
    return pence if pence > 0 else None


HISTORY_SQL = """
    SELECT t.amount_pence, t.note, t.created_at, t.id AS sort_id,
           (t.sender_id = :uid) AS outgoing,
           CASE WHEN t.sender_id = :uid THEN r.full_name ELSE s.full_name END AS other_name
    FROM transactions t
    LEFT JOIN users s ON t.sender_id = s.id
    JOIN users r ON t.receiver_id = r.id
    WHERE t.sender_id = :uid OR t.receiver_id = :uid
    UNION ALL
    SELECT amount_pence + fee_pence,
           CASE WHEN country = 'GB' THEN 'Bank transfer' ELSE 'International' END
             || COALESCE(' · ' || NULLIF(reference, ''), CASE WHEN country = 'GB' THEN '' ELSE ' · ' || country END),
           created_at, id + 2000000000, 1, recipient_name
    FROM intl_transfers WHERE user_id = :uid
    UNION ALL
    SELECT ABS(amount_pence), reason, created_at, id + 1000000000,
           (amount_pence < 0), COALESCE(NULLIF(counterparty, ''), 'Trustwide Bank')
    FROM adjustments WHERE user_id = :uid
"""


def get_history(user_id, limit=None):
    """A customer's payments and bank adjustments together, newest first."""
    sql = f"SELECT * FROM ({HISTORY_SQL}) ORDER BY created_at DESC, sort_id DESC"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return get_db().execute(sql, {"uid": user_id}).fetchall()


def move_money(sender, receiver, amount, note):
    """Move money from one customer to another. Returns an error message, or None if it worked."""
    db = get_db()
    # Take the money only if the balance is high enough (checked inside the same SQL)
    cur = db.execute(
        "UPDATE users SET balance_pence = balance_pence - ? WHERE id = ? AND balance_pence >= ?",
        (amount, sender["id"], amount),
    )
    if cur.rowcount == 0:
        db.rollback()
        return "Not enough money in your account."
    db.execute("UPDATE users SET balance_pence = balance_pence + ? WHERE id = ?", (amount, receiver["id"]))
    db.execute("INSERT INTO transactions (sender_id, receiver_id, amount_pence, note) VALUES (?, ?, ?, ?)",
               (sender["id"], receiver["id"], amount, note))
    db.commit()  # all changes are saved together, or none are
    return None


# ---------- Public pages ----------

@app.route("/")
def home():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/products")
def products_page():
    return render_template("products.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not full_name or not email or len(password) < 8:
            flash("Fill in every field. Password must be at least 8 characters.", "error")
            return render_template("register.html")

        db = get_db()
        try:
            cur = db.execute(
                "INSERT INTO users (full_name, email, password_hash, balance_pence, created_at) "
                "VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)",
                (full_name, email, generate_password_hash(password), STARTING_BALANCE_PENCE),
            )
            db.commit()
        except sqlite3.IntegrityError:
            flash("An account with that email already exists.", "error")
            return render_template("register.html")

        # Log the new customer straight in and send their welcome messages
        user_id = cur.lastrowid
        details = account_details(user_id)
        first_name = full_name.split()[0]
        notify(db, user_id, "email", email, "Welcome to Trustwide Bank",
               f"Hi {first_name},\n\nYour Trustwide Bank account is open.\n\n"
               f"Sort code: {details['sort_code']}\nAccount number: {details['account_number']}\n\n"
               "Log in any time to see your balance and make payments.\n\n"
               "Trustwide Bank will never ask for your password by email or phone.\n\nThe Trustwide Bank team")

        session.clear()
        session["user_id"] = user_id
        return redirect(url_for("welcome"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = find_user_by_email(request.form.get("email", ""))
        if user is None or not check_password_hash(user["password_hash"], request.form.get("password", "")):
            flash("Wrong email or password.", "error")
            return render_template("login.html")
        session.clear()
        session["user_id"] = user["id"]
        return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("home"))


# ---------- Online banking ----------

@app.route("/welcome")
@login_required
def welcome():
    user = current_user()
    sent = get_db().execute(
        "SELECT channel, status FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user["id"],)
    ).fetchall()
    return render_template("welcome.html", user=user, account=account_details(user["id"]), sent=sent)


@app.route("/dashboard")
@login_required
def dashboard():
    user = current_user()
    db = get_db()
    history = get_history(user["id"], limit=20)

    # Money in and out since the 1st of this month
    month = db.execute(f"""
        SELECT COALESCE(SUM(CASE WHEN NOT outgoing THEN amount_pence END), 0) AS money_in,
               COALESCE(SUM(CASE WHEN outgoing THEN amount_pence END), 0) AS money_out
        FROM ({HISTORY_SQL}) WHERE created_at >= date('now', 'start of month')
    """, {"uid": user["id"]}).fetchone()

    to_pay = db.execute("""
        SELECT r.*, u.full_name AS requester_name FROM money_requests r
        JOIN users u ON r.requester_id = u.id
        WHERE r.payer_id = ? AND r.status = 'pending' ORDER BY r.id DESC
    """, (user["id"],)).fetchall()

    glance = None
    if is_admin(user):
        glance = db.execute("""
            SELECT (SELECT COUNT(*) FROM users) AS customers,
                   (SELECT COALESCE(SUM(balance_pence), 0) FROM users) AS deposits,
                   (SELECT COUNT(*) FROM applications WHERE status = 'pending')
                     + (SELECT COUNT(*) FROM intl_transfers WHERE status = 'processing') AS pending,
                   (SELECT COUNT(*) FROM chat_messages WHERE sender = 'customer' AND seen_by_admin = 0) AS unread,
                   (SELECT COUNT(*) FROM users WHERE created_at >= date('now')) AS new_today
        """).fetchone()

    return render_template("dashboard.html", user=user, history=history, month=month,
                           account=account_details(user["id"]), to_pay=to_pay, glance=glance)


def find_user_by_account(sort_code, account_number):
    """Find the Trustwide customer who owns this sort code and account number, if any."""
    if sort_code != SORT_CODE:
        return None
    for row in get_db().execute("SELECT * FROM users"):
        if account_details(row["id"])["account_number"] == account_number:
            return row
    return None


@app.route("/transfer", methods=["GET", "POST"])
@login_required
def transfer():
    """UK payments by name, sort code and account number."""
    user = current_user()
    db = get_db()
    if request.method == "POST":
        name = request.form.get("recipient_name", "").strip()[:80]
        sort_code = intl.clean_sort_code(request.form.get("sort_code"))
        account_number = intl.clean_account_number(request.form.get("account_number"))
        amount = to_pence(request.form.get("amount"))
        note = request.form.get("note", "").strip()[:60]
        error = None

        if len(name) < 2:
            error = "Enter the full name on the account you're paying."
        elif sort_code is None:
            error = "Enter a 6-digit sort code, e.g. 12-34-56."
        elif account_number is None:
            error = "Enter an 8-digit account number."
        elif amount is None:
            error = "Enter an amount greater than £0."

        receiver = None if error else find_user_by_account(sort_code, account_number)
        if not error and receiver and receiver["id"] == user["id"]:
            error = "You can't send money to your own account."
        if not error and receiver:
            # Check the name before any money moves (like Confirmation of Payee)
            check = intl.names_match(name, receiver["full_name"])
            if check == "no":
                error = "The name doesn't match this account. Check the details with the person you're paying."
            elif check == "close" and request.form.get("confirm_close") != "yes":
                flash(f"Close match: this account is in the name of {receiver['full_name']}. "
                      "If that's who you meant, tick the box and send again.", "error")
                return render_template("transfer.html", user=user, account=account_details(user["id"]),
                                       recent=recent_uk_payments(user["id"]), close_match=receiver["full_name"])

        if error:
            flash(error, "error")
        elif receiver:
            # Trustwide to Trustwide: instant
            problem = move_money(user, receiver, amount, note)
            if problem:
                flash(problem, "error")
            else:
                notify(db, receiver["id"], "email", receiver["email"], f"You've received {money(amount)}",
                       f"Hi {receiver['full_name'].split()[0]},\n\n{user['full_name']} sent you {money(amount)}"
                       f"{' (reference: ' + note + ')' if note else ''}. It's already in your account.\n\nThe Trustwide Bank team")
                flash(f"Sent {money(amount)} to {receiver['full_name']}. It has arrived.", "success")
                return redirect(url_for("dashboard"))
        else:
            # Another UK bank: take the money now and send it for processing
            cur = db.execute("UPDATE users SET balance_pence = balance_pence - ? WHERE id = ? AND balance_pence >= ?",
                             (amount, user["id"], amount))
            if cur.rowcount == 0:
                db.rollback()
                flash("Not enough money in your account.", "error")
            else:
                details = {"Sort code": sort_code, "Account number": account_number}
                db.execute("""INSERT INTO intl_transfers (user_id, country, currency, recipient_name, details, amount_pence,
                              fee_pence, rate, amount_foreign, reference) VALUES (?, 'GB', 'GBP', ?, ?, ?, 0, 1, ?, ?)""",
                           (user["id"], name, json.dumps(details), amount, amount / 100, note))
                db.commit()
                notify(db, user["id"], "email", user["email"], f"Your payment to {name} is on its way",
                       f"Hi {user['full_name'].split()[0]},\n\nYou sent {money(amount)} to {name} "
                       f"(sort code {sort_code}, account {account_number}).\n\nWe'll email you when it arrives.\n\nThe Trustwide Bank team")
                flash(f"Sent {money(amount)} to {name}. It's on its way to their bank.", "success")
                return redirect(url_for("transfer") + "#recent")

    return render_template("transfer.html", user=user, account=account_details(user["id"]),
                           recent=recent_uk_payments(user["id"]))


def recent_uk_payments(user_id):
    """The customer's last UK payments: instant ones to Trustwide customers and ones sent to other banks."""
    return get_db().execute("""
        SELECT * FROM (
            SELECT r.full_name AS name, t.amount_pence, t.note, t.created_at, 'arrived' AS status, 'Trustwide Bank' AS bank
            FROM transactions t JOIN users r ON t.receiver_id = r.id WHERE t.sender_id = :uid
            UNION ALL
            SELECT recipient_name, amount_pence, reference, created_at, status, 'Other UK bank'
            FROM intl_transfers WHERE user_id = :uid AND country = 'GB'
        ) ORDER BY created_at DESC LIMIT 10
    """, {"uid": user_id}).fetchall()


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = current_user()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        if not full_name:
            flash("Your name cannot be empty.", "error")
        else:
            get_db().execute("UPDATE users SET full_name = ? WHERE id = ?", (full_name, user["id"]))
            get_db().commit()
            flash("Your details have been updated.", "success")
            return redirect(url_for("profile"))
    return render_template("profile.html", user=user, account=account_details(user["id"]))


@app.route("/services")
@login_required
def services():
    user = current_user()
    db = get_db()
    pots = db.execute("SELECT * FROM pots WHERE user_id = ? ORDER BY id", (user["id"],)).fetchall()
    my_requests = db.execute("""
        SELECT r.*, u.full_name AS payer_name FROM money_requests r
        JOIN users u ON r.payer_id = u.id WHERE r.requester_id = ? ORDER BY r.id DESC LIMIT 10
    """, (user["id"],)).fetchall()
    my_apps = db.execute("SELECT * FROM applications WHERE user_id = ? ORDER BY id DESC", (user["id"],)).fetchall()
    return render_template("services.html", user=user, account=account_details(user["id"]),
                           pots=pots, my_requests=my_requests, my_apps=my_apps)


@app.route("/pots", methods=["POST"])
@login_required
def create_pot():
    name = request.form.get("name", "").strip()[:40]
    target = to_pence(request.form.get("target"))
    if not name or target is None:
        flash("Give your pot a name and a target above £0.", "error")
    else:
        get_db().execute("INSERT INTO pots (user_id, name, target_pence) VALUES (?, ?, ?)",
                         (session["user_id"], name, target))
        get_db().commit()
        flash(f"Pot '{name}' created.", "success")
    return redirect(url_for("services") + "#pots")


@app.route("/pots/<int:pot_id>/move", methods=["POST"])
@login_required
def move_pot(pot_id):
    db = get_db()
    pot = db.execute("SELECT * FROM pots WHERE id = ? AND user_id = ?", (pot_id, session["user_id"])).fetchone()
    amount = to_pence(request.form.get("amount"))
    direction = request.form.get("direction")
    if pot is None:
        abort(404)
    if amount is None:
        flash("Enter an amount greater than £0.", "error")
    elif direction == "in":
        cur = db.execute("UPDATE users SET balance_pence = balance_pence - ? WHERE id = ? AND balance_pence >= ?",
                         (amount, session["user_id"], amount))
        if cur.rowcount == 0:
            db.rollback()
            flash("Not enough money in your current account.", "error")
        else:
            db.execute("UPDATE pots SET balance_pence = balance_pence + ? WHERE id = ?", (amount, pot_id))
            db.commit()
            flash(f"Added {money(amount)} to {pot['name']}.", "success")
    else:
        cur = db.execute("UPDATE pots SET balance_pence = balance_pence - ? WHERE id = ? AND balance_pence >= ?",
                         (amount, pot_id, amount))
        if cur.rowcount == 0:
            db.rollback()
            flash("That pot doesn't have that much in it.", "error")
        else:
            db.execute("UPDATE users SET balance_pence = balance_pence + ? WHERE id = ?", (amount, session["user_id"]))
            db.commit()
            flash(f"Moved {money(amount)} back to your current account.", "success")
    return redirect(url_for("services") + "#pots")


@app.route("/requests", methods=["POST"])
@login_required
def request_money():
    user = current_user()
    payer = find_user_by_email(request.form.get("from_email", ""))
    amount = to_pence(request.form.get("amount"))
    note = request.form.get("note", "").strip()[:100]
    if amount is None:
        flash("Enter an amount greater than £0.", "error")
    elif payer is None:
        flash("No Trustwide Bank customer has that email.", "error")
    elif payer["id"] == user["id"]:
        flash("You cannot request money from yourself.", "error")
    else:
        db = get_db()
        db.execute("INSERT INTO money_requests (requester_id, payer_id, amount_pence, note) VALUES (?, ?, ?, ?)",
                   (user["id"], payer["id"], amount, note))
        db.commit()
        notify(db, payer["id"], "email", payer["email"], f"{user['full_name']} requested {money(amount)}",
               f"Hi {payer['full_name'].split()[0]},\n\n{user['full_name']} has asked you for {money(amount)}"
               f"{' for ' + note if note else ''}.\n\nLog in to Trustwide Bank to pay or decline.\n\nThe Trustwide Bank team")
        flash(f"Request for {money(amount)} sent to {payer['full_name']}.", "success")
    return redirect(url_for("services") + "#requests")


@app.route("/requests/<int:req_id>/<action>", methods=["POST"])
@login_required
def answer_request(req_id, action):
    db = get_db()
    req = db.execute("SELECT * FROM money_requests WHERE id = ? AND payer_id = ? AND status = 'pending'",
                     (req_id, session["user_id"])).fetchone()
    if req is None or action not in ("pay", "decline"):
        abort(404)
    if action == "decline":
        db.execute("UPDATE money_requests SET status = 'declined' WHERE id = ?", (req_id,))
        db.commit()
        flash("Request declined.", "success")
    else:
        requester = db.execute("SELECT * FROM users WHERE id = ?", (req["requester_id"],)).fetchone()
        error = move_money(current_user(), requester, req["amount_pence"], req["note"] or "Money request")
        if error:
            flash(error, "error")
        else:
            db.execute("UPDATE money_requests SET status = 'paid' WHERE id = ?", (req_id,))
            db.commit()
            flash(f"Paid {money(req['amount_pence'])} to {requester['full_name']}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/card/toggle", methods=["POST"])
@login_required
def toggle_card():
    db = get_db()
    db.execute("UPDATE users SET card_frozen = 1 - card_frozen WHERE id = ?", (session["user_id"],))
    db.commit()
    frozen = current_user()["card_frozen"]
    flash("Your card is frozen." if frozen else "Your card is unfrozen.", "success")
    return redirect(url_for("services") + "#card")


@app.route("/statement.csv")
@login_required
def statement():
    """Download all transactions as a CSV file that opens in Excel."""
    user = current_user()
    rows = list(reversed(get_history(user["id"])))

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Date", "Description", "Reference", "Money in (£)", "Money out (£)"])
    for r in rows:
        amount = f"{r['amount_pence'] / 100:.2f}"
        writer.writerow([r["created_at"], ("To " if r["outgoing"] else "From ") + r["other_name"],
                         r["note"] or "", "" if r["outgoing"] else amount, amount if r["outgoing"] else ""])
    return Response(output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=david-bank-statement.csv"})


@app.route("/apply/<product>", methods=["GET", "POST"])
@login_required
def apply(product):
    if product not in PRODUCTS:
        abort(404)
    user = current_user()
    if request.method == "POST":
        amount = to_pence(request.form.get("amount"))
        details = request.form.get("details", "").strip()[:500]
        if amount is None:
            flash("Enter an amount greater than £0.", "error")
        else:
            db = get_db()
            db.execute("INSERT INTO applications (user_id, product, amount_pence, details) VALUES (?, ?, ?, ?)",
                       (user["id"], product, amount, details))
            db.commit()
            name = PRODUCTS[product]["name"]
            notify(db, user["id"], "email", user["email"], f"We've received your {name} application",
                   f"Hi {user['full_name'].split()[0]},\n\nThanks for applying for a {name}. "
                   "Our team will review it and let you know the decision by email.\n\nThe Trustwide Bank team")
            flash(f"Application for a {name} sent. We'll email you with a decision.", "success")
            return redirect(url_for("services") + "#applications")
    return render_template("apply.html", user=user, product=PRODUCTS[product], key=product,
                           account=account_details(user["id"]))


# ---------- Admin ----------

@app.route("/admin")
@admin_required
def admin():
    db = get_db()
    customers = db.execute("SELECT * FROM users ORDER BY id DESC").fetchall()
    apps = db.execute("""
        SELECT a.*, u.full_name, u.email FROM applications a JOIN users u ON a.user_id = u.id
        ORDER BY a.status = 'pending' DESC, a.id DESC
    """).fetchall()
    outbox = db.execute("SELECT * FROM messages ORDER BY id DESC LIMIT 30").fetchall()
    intl_list = db.execute("""
        SELECT t.*, u.full_name, u.email FROM intl_transfers t JOIN users u ON t.user_id = u.id
        ORDER BY t.status = 'processing' DESC, t.id DESC LIMIT 30
    """).fetchall()
    adjustments = db.execute("""
        SELECT a.*, u.full_name FROM adjustments a JOIN users u ON a.user_id = u.id ORDER BY a.id DESC LIMIT 30
    """).fetchall()
    totals = db.execute("SELECT COUNT(*) AS customers, COALESCE(SUM(balance_pence), 0) AS deposits FROM users").fetchone()
    return render_template("admin.html", user=current_user(), customers=customers, apps=apps,
                           outbox=outbox, totals=totals, account_details=account_details, adjustments=adjustments,
                           intl_list=intl_list, countries=intl.ALL_COUNTRIES)


@app.route("/admin/customers/<int:user_id>/balance", methods=["POST"])
@admin_required
def adjust_balance(user_id):
    """Admin tool: add money, take money out, or set an exact balance. Every change is logged."""
    db = get_db()
    customer = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if customer is None:
        abort(404)
    action = request.form.get("action")
    reason = request.form.get("reason", "").strip()[:100]
    counterparty = request.form.get("counterparty", "").strip()[:60]  # who the money shows as from/to
    amount = to_pence(request.form.get("amount"))
    if action == "set":  # an exact balance of £0 is allowed
        try:
            amount = round(float(request.form.get("amount")) * 100)
        except (TypeError, ValueError):
            amount = None
        if amount is not None and amount < 0:
            amount = None

    if amount is None or action not in ("deposit", "withdraw", "set"):
        flash("Enter a valid amount.", "error")
        return redirect(url_for("admin") + "#customers")

    # Work out the change in pence (positive adds money, negative takes it away)
    change = {"deposit": amount, "withdraw": -amount, "set": amount - customer["balance_pence"]}[action]
    if customer["balance_pence"] + change < 0:
        flash(f"{customer['full_name']} only has {money(customer['balance_pence'])}, so you can't take out that much.", "error")
        return redirect(url_for("admin") + "#customers")
    if change == 0:
        flash("The balance is already that amount.", "error")
        return redirect(url_for("admin") + "#customers")

    default_reason = {"deposit": "Deposit", "withdraw": "Withdrawal", "set": "Balance adjustment"}[action]
    db.execute("UPDATE users SET balance_pence = balance_pence + ? WHERE id = ?", (change, user_id))
    db.execute("INSERT INTO adjustments (user_id, admin_id, amount_pence, reason, counterparty) VALUES (?, ?, ?, ?, ?)",
               (user_id, session["user_id"], change, reason or default_reason, counterparty or None))
    db.commit()  # the new balance and its log entry are saved together
    flash(f"{customer['full_name']}'s balance is now {money(customer['balance_pence'] + change)} "
          f"({'+' if change > 0 else '−'}{money(abs(change))}).", "success")
    return redirect(url_for("admin") + "#customers")


@app.route("/admin/applications/<int:app_id>/<decision>", methods=["POST"])
@admin_required
def decide_application(app_id, decision):
    if decision not in ("approved", "declined"):
        abort(404)
    db = get_db()
    application = db.execute("""
        SELECT a.*, u.full_name, u.email FROM applications a JOIN users u ON a.user_id = u.id
        WHERE a.id = ? AND a.status = 'pending'
    """, (app_id,)).fetchone()
    if application is None:
        abort(404)
    db.execute("UPDATE applications SET status = ? WHERE id = ?", (decision, app_id))
    db.commit()

    name = PRODUCTS[application["product"]]["name"]
    first = application["full_name"].split()[0]
    notify(db, application["user_id"], "email", application["email"], f"Your {name} application has been {decision}",
           f"Hi {first},\n\nYour application for a {name} has been {decision}.\n\n"
           "Log in to Trustwide Bank for more details.\n\nThe Trustwide Bank team")
    flash(f"Application {decision} and the customer has been told.", "success")
    return redirect(url_for("admin"))


# ---------- International transfers ----------

@app.route("/api/fx")
@login_required
def api_fx():
    """Exchange rates, fee and country rules for the international transfer form."""
    rates, live = intl.get_rates()
    return jsonify(rates=rates, live=live, fee_pence=intl.INTERNATIONAL_FEE_PENCE, countries=intl.countries_for_page())


@app.route("/international", methods=["GET", "POST"])
@login_required
def international():
    user = current_user()
    db = get_db()
    if request.method == "POST":
        country = request.form.get("country", "")
        recipient = request.form.get("recipient_name", "").strip()[:80]
        reference = request.form.get("reference", "").strip()[:60]
        amount = to_pence(request.form.get("amount"))
        error = None

        if country not in intl.COUNTRIES:
            error = "Choose the country you're sending to."
        elif len(recipient) < 2:
            error = "Enter the recipient's full name as it appears on their account."
        elif amount is None or amount < 100:
            error = "The smallest international transfer is £1."

        details = {}
        if not error:
            name, currency, flag, fields = intl.COUNTRIES[country]
            for field, label, kind in fields:
                value = request.form.get(field, "").strip()
                problem = intl.check_field(kind, value, country)
                if problem:
                    error = problem
                    break
                if value:
                    details[label.split(" (")[0]] = value.upper() if kind in ("iban", "swift", "swift_optional", "ifsc") else value

        if error:
            flash(error, "error")
        else:
            rates, live = intl.get_rates()
            fee = intl.INTERNATIONAL_FEE_PENCE
            total = amount + fee
            # Take the amount plus the fee only if the balance covers it (checked inside the same SQL)
            cur = db.execute("UPDATE users SET balance_pence = balance_pence - ? WHERE id = ? AND balance_pence >= ?",
                             (total, user["id"], total))
            if cur.rowcount == 0:
                db.rollback()
                flash(f"Not enough money. You need {money(total)} including the {money(fee)} fee.", "error")
            else:
                rate = rates[currency]
                received = round(amount / 100 * rate, 2)
                db.execute("""INSERT INTO intl_transfers (user_id, country, currency, recipient_name, details, amount_pence,
                              fee_pence, rate, amount_foreign, reference) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                           (user["id"], country, currency, recipient, json.dumps(details), amount, fee, rate, received, reference))
                db.commit()
                notify(db, user["id"], "email", user["email"], f"Your transfer to {recipient} is on its way",
                       f"Hi {user['full_name'].split()[0]},\n\nYou sent {money(amount)} to {recipient} in {name}.\n"
                       f"They will receive about {received:,.2f} {currency} (rate £1 = {rate:,.4f} {currency}).\n"
                       f"Fee: {money(fee)}. Total taken from your account: {money(total)}.\n\n"
                       "International transfers usually arrive in 1 to 3 working days. We'll email you when it's done.\n\n"
                       "The Trustwide Bank team")
                flash(f"Sent {money(amount)} to {recipient} ({flag} {name}). They'll receive about {received:,.2f} {currency}.", "success")
                return redirect(url_for("international") + "#history")

    transfers = db.execute("SELECT * FROM intl_transfers WHERE user_id = ? AND country != 'GB' ORDER BY id DESC LIMIT 20",
                           (user["id"],)).fetchall()
    return render_template("international.html", user=user, account=account_details(user["id"]),
                           transfers=transfers, countries=intl.COUNTRIES, fee=intl.INTERNATIONAL_FEE_PENCE)


@app.route("/admin/international/<int:transfer_id>/<decision>", methods=["POST"])
@admin_required
def decide_international(transfer_id, decision):
    """Admin marks an international transfer as completed, or returns the money (amount and fee) to the customer."""
    if decision not in ("completed", "returned"):
        abort(404)
    db = get_db()
    t = db.execute("""SELECT t.*, u.full_name, u.email FROM intl_transfers t JOIN users u ON t.user_id = u.id
                      WHERE t.id = ? AND t.status = 'processing'""", (transfer_id,)).fetchone()
    if t is None:
        abort(404)
    db.execute("UPDATE intl_transfers SET status = ? WHERE id = ?", (decision, transfer_id))
    country = intl.ALL_COUNTRIES[t["country"]][0]
    if decision == "returned":
        refund = t["amount_pence"] + t["fee_pence"]
        db.execute("UPDATE users SET balance_pence = balance_pence + ? WHERE id = ?", (refund, t["user_id"]))
        db.execute("INSERT INTO adjustments (user_id, admin_id, amount_pence, reason, counterparty) VALUES (?, ?, ?, ?, ?)",
                   (t["user_id"], session["user_id"], refund, "Returned international transfer", t["recipient_name"]))
    db.commit()  # the status, refund and log entry are saved together

    first = t["full_name"].split()[0]
    if decision == "completed":
        body = (f"Hi {first},\n\nYour transfer of {money(t['amount_pence'])} to {t['recipient_name']} in {country} has arrived. "
                f"They received {t['amount_foreign']:,.2f} {t['currency']}.\n\nThe Trustwide Bank team")
    else:
        body = (f"Hi {first},\n\nYour transfer to {t['recipient_name']} in {country} couldn't be completed, so we've returned "
                f"{money(t['amount_pence'] + t['fee_pence'])} (including the fee) to your account.\n\n"
                "Please check the recipient's details and try again.\n\nThe Trustwide Bank team")
    notify(db, t["user_id"], "email", t["email"], f"Your international transfer has been {decision}", body)
    flash(f"Transfer {decision}. {t['full_name']} has been emailed.", "success")
    return redirect(url_for("admin") + "#international")


# ---------- Markets ----------

@app.route("/markets")
@login_required
def markets():
    return render_template("markets.html", user=current_user())


@app.route("/api/markets")
@login_required
def api_markets():
    """Live prices as JSON, read by the dashboard and markets page every minute."""
    return jsonify(get_markets())


@app.route("/api/news")
@login_required
def api_news():
    """Latest business and crypto headlines as JSON."""
    return jsonify(news=get_news())


# ---------- Support chat ----------

def chat_json(rows):
    return [{"id": r["id"], "sender": r["sender"], "body": r["body"], "time": r["created_at"][11:16]} for r in rows]


@app.route("/support")
@login_required
def support():
    if is_admin(current_user()):
        return redirect(url_for("admin_chat"))
    return render_template("support.html", user=current_user())


@app.route("/api/chat", methods=["GET", "POST"])
@login_required
def api_chat():
    """Customer side: read the conversation, or send a new message to the bank."""
    user = current_user()
    db = get_db()
    if request.method == "POST":
        body = (request.get_json(silent=True) or {}).get("body", "").strip()[:1000]
        if not body:
            return jsonify(error="Message is empty."), 400
        # Was the bank already up to date with this chat? If so, email the admin about the new message.
        waiting = db.execute("SELECT COUNT(*) FROM chat_messages WHERE user_id = ? AND sender = 'customer' "
                             "AND seen_by_admin = 0", (user["id"],)).fetchone()[0]
        db.execute("INSERT INTO chat_messages (user_id, sender, body, seen_by_user) VALUES (?, 'customer', ?, 1)",
                   (user["id"], body))
        db.commit()
        admin_email = os.environ.get("ADMIN_EMAIL")
        if waiting == 0 and admin_email:
            notify(db, None, "email", admin_email, f"New chat message from {user['full_name']}",
                   f"{user['full_name']} ({user['email']}) wrote:\n\n{body}\n\nReply from the Admin > Support chat page.")
    rows = db.execute("SELECT * FROM chat_messages WHERE user_id = ? ORDER BY id", (user["id"],)).fetchall()
    db.execute("UPDATE chat_messages SET seen_by_user = 1 WHERE user_id = ? AND sender = 'admin'", (user["id"],))
    db.commit()
    return jsonify(messages=chat_json(rows))


@app.route("/admin/chat")
@admin_required
def admin_chat():
    return render_template("admin_chat.html", user=current_user(), selected=request.args.get("user", type=int))


@app.route("/api/admin/chats")
@admin_required
def api_admin_chats():
    """Admin side: every customer conversation with its last message and unread count."""
    rows = get_db().execute("""
        SELECT u.id, u.full_name, u.email,
               (SELECT body FROM chat_messages WHERE user_id = u.id ORDER BY id DESC LIMIT 1) AS last_body,
               (SELECT created_at FROM chat_messages WHERE user_id = u.id ORDER BY id DESC LIMIT 1) AS last_time,
               (SELECT COUNT(*) FROM chat_messages WHERE user_id = u.id AND sender = 'customer'
                    AND seen_by_admin = 0) AS unread
        FROM users u
        WHERE EXISTS (SELECT 1 FROM chat_messages WHERE user_id = u.id)
        ORDER BY last_time DESC
    """).fetchall()
    return jsonify(chats=[{"id": r["id"], "name": r["full_name"], "email": r["email"], "initials": initials(r["full_name"]),
                           "last": r["last_body"], "time": (r["last_time"] or "")[11:16], "unread": r["unread"]}
                          for r in rows])


@app.route("/api/admin/chat/<int:user_id>", methods=["GET", "POST"])
@admin_required
def api_admin_chat(user_id):
    """Admin side: read one customer's conversation, or reply to it."""
    db = get_db()
    customer = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if customer is None:
        abort(404)
    if request.method == "POST":
        body = (request.get_json(silent=True) or {}).get("body", "").strip()[:1000]
        if not body:
            return jsonify(error="Message is empty."), 400
        # Email the customer only for the first reply they haven't seen yet, so they aren't flooded
        unseen = db.execute("SELECT COUNT(*) FROM chat_messages WHERE user_id = ? AND sender = 'admin' "
                            "AND seen_by_user = 0", (user_id,)).fetchone()[0]
        db.execute("INSERT INTO chat_messages (user_id, sender, body, seen_by_admin) VALUES (?, 'admin', ?, 1)",
                   (user_id, body))
        db.commit()
        if unseen == 0:
            notify(db, user_id, "email", customer["email"], "You have a new message from Trustwide Bank",
                   f"Hi {customer['full_name'].split()[0]},\n\nWe've replied to your message. "
                   "Log in to Trustwide Bank and open Support chat to read it.\n\nThe Trustwide Bank team")
    rows = db.execute("SELECT * FROM chat_messages WHERE user_id = ? ORDER BY id", (user_id,)).fetchall()
    db.execute("UPDATE chat_messages SET seen_by_admin = 1 WHERE user_id = ? AND sender = 'customer'", (user_id,))
    db.commit()
    return jsonify(customer={"name": customer["full_name"], "email": customer["email"],
                             "initials": initials(customer["full_name"])}, messages=chat_json(rows))


init_db()  # make sure the tables exist when the app starts

if __name__ == "__main__":
    app.run(debug=True)
