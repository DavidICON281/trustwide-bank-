"""International banking: IBANs, the bank's SWIFT/BIC, supported countries, account checks and exchange rates."""

import json
import re
import time
import urllib.request

BANK_CODE = "TRWB"           # 4-letter bank code used in the IBAN and BIC (preview, not registered with SWIFT)
BANK_BIC = "TRWBGB2L"        # TRWB = bank, GB = country, 2L = London
INTERNATIONAL_FEE_PENCE = 499  # flat £4.99 per international transfer


# ---------- IBAN ----------

def _iban_check_digits(country, bban):
    """Standard IBAN check digits (ISO 13616): move country to the end, letters to numbers, mod 97."""
    rearranged = bban + country + "00"
    number = "".join(str(int(ch, 36)) for ch in rearranged)  # A=10, B=11 ... Z=35
    return f"{98 - int(number) % 97:02d}"


def make_iban(sort_code, account_number):
    """Build a UK-format IBAN, e.g. GB82 TRWB 9941 0710 0482 71."""
    bban = BANK_CODE + sort_code.replace("-", "") + account_number
    return "GB" + _iban_check_digits("GB", bban) + bban


def format_iban(iban):
    """Show an IBAN in groups of 4 so it's easy to read."""
    return " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))


def valid_iban(iban, country):
    """Check the country prefix, length and checksum of an IBAN."""
    iban = re.sub(r"\s", "", iban or "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", iban) or not iban.startswith(country):
        return False
    rearranged = iban[4:] + iban[:4]
    return int("".join(str(int(ch, 36)) for ch in rearranged)) % 97 == 1


def valid_swift(code):
    """8 or 11 characters: bank (4 letters), country (2 letters), location (2), optional branch (3)."""
    return bool(re.fullmatch(r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?", (code or "").strip().upper()))


def valid_aba(routing):
    """US routing number: 9 digits with a weighted checksum."""
    if not re.fullmatch(r"\d{9}", routing or ""):
        return False
    d = [int(x) for x in routing]
    return (3 * (d[0] + d[3] + d[6]) + 7 * (d[1] + d[4] + d[7]) + (d[2] + d[5] + d[8])) % 10 == 0


# ---------- Countries ----------
# Each field: (form name, label, kind). The kind decides how the value is checked.
IBAN_FIELDS = [("iban", "IBAN", "iban"), ("swift", "SWIFT / BIC (optional)", "swift_optional")]

COUNTRIES = {
    "DE": ("Germany", "EUR", "🇩🇪", IBAN_FIELDS),
    "FR": ("France", "EUR", "🇫🇷", IBAN_FIELDS),
    "ES": ("Spain", "EUR", "🇪🇸", IBAN_FIELDS),
    "IT": ("Italy", "EUR", "🇮🇹", IBAN_FIELDS),
    "NL": ("Netherlands", "EUR", "🇳🇱", IBAN_FIELDS),
    "IE": ("Ireland", "EUR", "🇮🇪", IBAN_FIELDS),
    "PT": ("Portugal", "EUR", "🇵🇹", IBAN_FIELDS),
    "PL": ("Poland", "PLN", "🇵🇱", IBAN_FIELDS),
    "CH": ("Switzerland", "CHF", "🇨🇭", IBAN_FIELDS),
    "AE": ("United Arab Emirates", "AED", "🇦🇪", IBAN_FIELDS),
    "US": ("United States", "USD", "🇺🇸", [("routing", "Routing number (ABA, 9 digits)", "aba"),
                                         ("account", "Account number", "digits:4-17")]),
    "CA": ("Canada", "CAD", "🇨🇦", [("swift", "SWIFT / BIC", "swift"), ("account", "Account number", "digits:7-12")]),
    "NG": ("Nigeria", "NGN", "🇳🇬", [("bank", "Bank name", "text"), ("account", "Account number (NUBAN, 10 digits)", "digits:10-10"),
                                   ("swift", "SWIFT / BIC (optional)", "swift_optional")]),
    "GH": ("Ghana", "GHS", "🇬🇭", [("bank", "Bank name", "text"), ("account", "Account number", "digits:10-16"),
                                 ("swift", "SWIFT / BIC", "swift")]),
    "KE": ("Kenya", "KES", "🇰🇪", [("bank", "Bank name", "text"), ("account", "Account number", "digits:6-16"),
                                 ("swift", "SWIFT / BIC", "swift")]),
    "ZA": ("South Africa", "ZAR", "🇿🇦", [("bank", "Bank name", "text"), ("account", "Account number", "digits:7-11"),
                                        ("swift", "SWIFT / BIC", "swift")]),
    "IN": ("India", "INR", "🇮🇳", [("ifsc", "IFSC code", "ifsc"), ("account", "Account number", "digits:9-18")]),
    "AU": ("Australia", "AUD", "🇦🇺", [("bsb", "BSB (6 digits)", "digits:6-6"), ("account", "Account number", "digits:6-9")]),
}

# Used if live rates can't be fetched (approximate GBP rates, shown as approximate)
FALLBACK_RATES = {"EUR": 1.19, "PLN": 5.1, "CHF": 1.12, "AED": 4.67, "USD": 1.27, "CAD": 1.75, "NGN": 1950.0,
                  "GHS": 15.5, "KES": 164.0, "ZAR": 23.4, "INR": 107.0, "AUD": 1.93}


def check_field(kind, value, country):
    """Return an error message for one recipient detail, or None if it looks right."""
    value = (value or "").strip()
    if kind == "iban":
        return None if valid_iban(value, country) else f"Enter a valid {country} IBAN (it must start with {country})."
    if kind == "swift":
        return None if valid_swift(value) else "Enter a valid SWIFT/BIC code (8 or 11 characters)."
    if kind == "swift_optional":
        return None if not value or valid_swift(value) else "That SWIFT/BIC code doesn't look right."
    if kind == "aba":
        return None if valid_aba(value) else "Enter a valid 9-digit US routing number."
    if kind == "ifsc":
        return None if re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", value.upper()) else "Enter a valid IFSC code, e.g. HDFC0001234."
    if kind == "text":
        return None if 2 <= len(value) <= 60 else "Enter the bank's name."
    if kind.startswith("digits:"):
        low, high = map(int, kind.split(":")[1].split("-"))
        digits = re.sub(r"[\s-]", "", value)
        ok = digits.isdigit() and low <= len(digits) <= high
        size = f"{low}" if low == high else f"{low} to {high}"
        return None if ok else f"The account details must be {size} digits."
    return None


def countries_for_page():
    """Country list in the shape the web page needs."""
    return {code: {"name": n, "currency": cur, "flag": flag,
                   "fields": [{"name": f, "label": label, "kind": kind} for f, label, kind in fields]}
            for code, (n, cur, flag, fields) in sorted(COUNTRIES.items(), key=lambda kv: kv[1][0])}


# ---------- Exchange rates ----------
_rates_cache = {"time": 0, "rates": None, "live": False}


def get_rates():
    """How much of each currency £1 buys. Live rates are cached for an hour."""
    if _rates_cache["rates"] and time.time() - _rates_cache["time"] < 3600:
        return _rates_cache["rates"], _rates_cache["live"]
    try:
        request = urllib.request.Request("https://open.er-api.com/v6/latest/GBP", headers={"User-Agent": "TrustwideBank/1.0"})
        with urllib.request.urlopen(request, timeout=8) as response:
            data = json.loads(response.read())
        rates = {cur: data["rates"][cur] for cur in FALLBACK_RATES if cur in data.get("rates", {})}
        live = data.get("result") == "success" and len(rates) == len(FALLBACK_RATES)
        if not live:
            rates = {**FALLBACK_RATES, **rates}
    except Exception:  # offline or the service is down
        rates, live = (_rates_cache["rates"] or FALLBACK_RATES), _rates_cache["live"] if _rates_cache["rates"] else False
    _rates_cache.update(time=time.time(), rates=rates, live=live)
    return rates, live
