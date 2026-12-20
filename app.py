"""
The Real Price — what lands on top of the price.

A small, public fee calculator for the audience of The Real Price.
It applies published averages and medians (never a rule, never a quote)
and shows the arithmetic and the source next to every figure.

Run locally:  streamlit run app.py
"""

from __future__ import annotations

import hmac
import secrets as pysecrets
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import streamlit as st

try:                      # Streamlit always ships requests; the guard keeps that from ever being load-bearing.
    import requests
except Exception:         # pragma: no cover
    requests = None

# --------------------------------------------------------------------------
# Page setup and look
# --------------------------------------------------------------------------

st.set_page_config(
    page_title="The Real Price — what lands on top",
    page_icon="🏷️",
    layout="centered",
    initial_sidebar_state="collapsed",
)

CSS = """
<style>
html, body, .stApp { background: #F7F4EC; }
.stApp { color: #17150F; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
.block-container { max-width: 520px; padding: 1.0rem 1.0rem 3rem 1.0rem; }
#MainMenu, footer, header { visibility: hidden; }

h1, h2, h3, .rp-title, .rp-word, .rp-big, .rp-total {
    font-family: Georgia, "Times New Roman", serif !important;
}

.rp-head { display: flex; align-items: center; gap: 10px; margin-bottom: 2px; }
.rp-word { font-family: Georgia, "Times New Roman", serif; font-size: 15px; letter-spacing: 0.18em; text-transform: uppercase; }
.rp-tag { font-size: 13px; color: #6B6558; margin: 0 0 22px 0; }

h1.rp-title { font-size: 30px; line-height: 1.2; margin: 0 0 10px 0; letter-spacing: -0.2px; }
.rp-lede { font-size: 16px; line-height: 1.5; color: #3B372C; margin: 0 0 22px 0; }

.rp-rule { border: 0; border-top: 1px solid #E3DCCB; margin: 22px 0; }

/* result card */
.rp-card { background: #FFFFFF; border: 1px solid #E3DCCB; border-radius: 14px; padding: 18px 16px 14px 16px; margin: 6px 0 14px 0; }
.rp-eyebrow { font-size: 11px; letter-spacing: 0.14em; text-transform: uppercase; color: #6B6558; margin-bottom: 6px; }
.rp-big { font-family: Georgia, "Times New Roman", serif; font-size: 38px; line-height: 1.05; letter-spacing: -0.5px; }
.rp-big.gold { color: #B8901F; }
.rp-sub { font-size: 15px; color: #3B372C; margin-top: 4px; }
.rp-total { font-family: Georgia, "Times New Roman", serif; font-size: 20px; margin-top: 10px; padding-top: 10px; border-top: 1px solid #E3DCCB; }
.rp-card .rp-lines { margin: 12px 0 0 0 !important; padding: 0 !important; list-style: none !important; }
.rp-card .rp-lines li { font-size: 15px; line-height: 1.45; color: #3B372C; padding: 0 0 9px 0 !important; margin: 0 !important; }
.rp-lines li b { color: #17150F; }
.rp-source { font-size: 12.5px; line-height: 1.45; color: #6B6558; margin-top: 10px; padding-top: 10px; border-top: 1px dashed #E3DCCB; }
.rp-honest { font-size: 13px; line-height: 1.45; color: #6B6558; font-style: italic; margin-top: 8px; }

.rp-foot { font-size: 13.5px; line-height: 1.6; color: #6B6558; margin-top: 8px; }
.rp-foot a { color: #17150F; text-decoration: none; border-bottom: 1px solid #B8901F; }

/* controls, phone-sized */
div[data-testid="stNumberInput"] input, div[data-baseweb="select"] > div {
    font-size: 17px !important; min-height: 46px;
    background-color: #FFFFFF !important; border-color: #E3DCCB !important;
}
div[data-baseweb="input"], div[data-baseweb="base-input"] { background-color: #FFFFFF !important; }
div[data-testid="stNumberInput"] button { background-color: #FFFFFF !important; border-color: #E3DCCB !important; }
label, .stSelectbox label, .stNumberInput label { font-size: 14.5px !important; color: #3B372C !important; }
.stButton > button { min-height: 46px; font-size: 16px; border-radius: 10px; }
div[data-testid="stExpander"] summary { font-size: 15px; }

/* the copyable summary has to wrap on a phone */
div[data-testid="stCode"] pre, div[data-testid="stCode"] code, .stCode pre {
    white-space: pre-wrap !important; word-break: break-word !important; overflow-wrap: anywhere !important;
    font-size: 14px !important; line-height: 1.45 !important;
}
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div { background-color: #FFFFFF !important; }
div[data-testid="stSelectbox"] div[class*="st-emotion-cache"] { background-color: #FFFFFF !important; }
div[data-testid="stSelectbox"] label, div[data-testid="stWidgetLabel"], div[data-testid="stWidgetLabel"] p,
div[data-testid="stSelectbox"] div[data-testid="stMarkdownContainer"] {
    background: transparent !important;
}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

# --------------------------------------------------------------------------
# Privacy-light usage counts.
#
# Optional. With nothing in the app secrets the page behaves exactly as it
# did before. Nothing below can raise, slow a calculation down or show an
# error to a visitor: every write happens on a background thread inside a
# try/except, and every read is only ever reached from the owner view.
#
# The only thing kept in a visitor's browser is one random number, so a
# returning visitor can be recognised without knowing who they are.
# --------------------------------------------------------------------------

EVENTS_TABLE = "events"
VISITOR_KEY = "rp_visitor"
VISITOR_TTL = timedelta(days=400)
OWNER_TZ = ZoneInfo("Africa/Cairo")
OWNER_MODE = "owner" in st.query_params
CATEGORY_NAMES = {
    "hotel": "Hotel night",
    "ticket": "Concert ticket",
    "delivery": "Food delivery",
    "air": "Airline ticket",
    "custom": "Own percentage",
}


def _secret(name: str) -> str:
    """One value from the [analytics] block of the app secrets, or ''."""
    try:
        value = st.secrets.get("analytics", {}).get(name, "")
    except Exception:
        return ""
    return str(value).strip() if value else ""


def _credentials(which: str):
    """(url, key) for writing or reading, or None when it is not configured."""
    url = _secret("supabase_url").rstrip("/")
    key = _secret(which)
    if not url or not key:
        return None
    return url, key


def _headers(key: str) -> dict:
    headers = {"apikey": key, "Content-Type": "application/json"}
    if key.startswith("eyJ"):   # the older JWT keys are also sent as a bearer token
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _send(payload: dict) -> None:
    pair = _credentials("supabase_key")
    if pair is None or requests is None:
        return
    url, key = pair
    try:
        requests.post(
            f"{url}/rest/v1/{EVENTS_TABLE}",
            json=payload,
            headers={**_headers(key), "Prefer": "return=minimal"},
            timeout=6,
        )
    except Exception:
        pass


def track(event: str, category: str | None = None) -> None:
    """Count one event in the background. Silent, and never in the way."""
    try:
        visitor = st.session_state.get("_rp_visitor")
        if not visitor:
            return
        payload = {"event_type": event, "visitor_id": visitor}
        if category:
            payload["category"] = category
        threading.Thread(target=_send, args=(payload,), daemon=True).start()
    except Exception:
        pass


def _visitor():
    """The random number this browser keeps, or None until it has answered."""
    known = st.session_state.get("_rp_visitor")

    # The storage element is mounted on every run, even once the id is known:
    # that is what carries a queued write out to the browser.
    store = None
    try:
        from streamlit_extras.local_storage_manager import local_storage_manager

        store = local_storage_manager(key="rp_browser_store")
    except Exception:
        store = None

    if known:
        return known
    try:
        if store is None:
            raise RuntimeError("no browser storage")
        if not store.ready():
            return None
        stored = store.get(VISITOR_KEY)
        if isinstance(stored, str) and len(stored) >= 12:
            st.session_state["_rp_visitor"] = stored
            return stored
        if st.session_state.get("_rp_seeded"):
            return None
        new_id = pysecrets.token_hex(12)
        st.session_state["_rp_visitor"] = new_id
        st.session_state["_rp_seeded"] = True
        store.set(VISITOR_KEY, new_id, expires_in=VISITOR_TTL)
        st.rerun()              # lets the browser keep it before the page settles
    except Exception:
        # No browser store to lean on. Count the visit anyway, with an id that
        # lasts only as long as this session, and keep it out of the visitor
        # counts in the owner view.
        fallback = st.session_state.get("_rp_visitor")
        if not fallback:
            fallback = "sess-" + pysecrets.token_hex(8)
            st.session_state["_rp_visitor"] = fallback
        return fallback


def _used(category: str, price, rate=None) -> None:
    """Count one calculation, once per distinct set of numbers in a session."""
    try:
        signature = f"{category}|{price}|{rate}"
        seen = st.session_state.setdefault("_rp_uses", [])
        if signature in seen:
            return
        seen.append(signature)
        track("use", category)
    except Exception:
        pass


if not OWNER_MODE and _visitor() and not st.session_state.get("_rp_viewed"):
    st.session_state["_rp_viewed"] = True
    track("view")


@st.cache_data(ttl=300, show_spinner=False)
def _load_events(url: str, key: str, days: int = 400) -> list:
    """Every counted event of the last 400 days. Only the owner view asks."""
    if requests is None:
        return []
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows: list = []
    offset, page = 0, 1000
    while offset < 50000:
        response = requests.get(
            f"{url}/rest/v1/{EVENTS_TABLE}",
            params={
                "select": "visitor_id,event_type,category,created_at",
                "created_at": f"gte.{since}",
                "order": "created_at.desc",
                "limit": page,
                "offset": offset,
            },
            headers=_headers(key),
            timeout=15,
        )
        response.raise_for_status()
        batch = response.json()
        rows.extend(batch)
        if len(batch) < page:
            break
        offset += page
    return rows


def _owner_view() -> None:
    """Behind ?owner=1 and the passcode in the secrets. Nothing else uses it."""
    st.markdown('<div class="rp-rule"></div>', unsafe_allow_html=True)
    st.markdown("### Counts / الإحصائيات")

    passcode = _secret("owner_passcode")
    if not passcode:
        st.info("Add owner_passcode to the [analytics] block of the secrets to open this view.")
        return

    entered = st.text_input("Passcode / كلمة السر", type="password", key="rp_owner_pass")
    if not entered:
        return
    try:
        allowed = hmac.compare_digest(entered, passcode)
    except Exception:
        allowed = entered == passcode
    if not allowed:
        st.warning("Wrong passcode.")
        return

    pair = _credentials("supabase_read_key")
    if pair is None:
        st.warning(
            "Add supabase_read_key (the secret key) to the [analytics] block to read the numbers."
        )
        return
    url, key = pair
    try:
        rows = _load_events(url, key)
    except Exception as error:
        st.error(f"Could not read the counts ({type(error).__name__}).")
        return

    now = datetime.now(OWNER_TZ)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_from = midnight - timedelta(days=6)
    month_from = midnight - timedelta(days=29)

    views = {"today": 0, "week": 0, "month": 0}
    uses_by_category: dict = {}
    uses_by_visitor: dict = {}
    first_seen: dict = {}
    last_seen: dict = {}
    unidentified = 0
    for row in rows:
        try:
            stamp = datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
            stamp = stamp.astimezone(OWNER_TZ)
        except Exception:
            continue
        visitor = str(row.get("visitor_id") or "?")
        if visitor.startswith("sess-"):      # a session with no browser id behind it
            unidentified += 1
            if row.get("event_type") == "view":
                if stamp >= midnight:
                    views["today"] += 1
                if stamp >= week_from:
                    views["week"] += 1
                if stamp >= month_from:
                    views["month"] += 1
            continue
        first_seen[visitor] = min(first_seen.get(visitor, stamp), stamp)
        last_seen[visitor] = max(last_seen.get(visitor, stamp), stamp)
        if row.get("event_type") == "view":
            if stamp >= midnight:
                views["today"] += 1
            if stamp >= week_from:
                views["week"] += 1
            if stamp >= month_from:
                views["month"] += 1
        elif row.get("event_type") == "use":
            category = str(row.get("category") or "unknown")
            uses_by_category[category] = uses_by_category.get(category, 0) + 1
            uses_by_visitor[visitor] = uses_by_visitor.get(visitor, 0) + 1

    def came_back(days: int) -> int:
        return sum(
            1
            for visitor, start in first_seen.items()
            if last_seen[visitor] - start >= timedelta(days=days)
        )

    top = st.columns(3)
    top[0].metric("Visits today", views["today"])
    top[1].metric("Visits, last 7 days", views["week"])
    top[2].metric("Visits, last 30 days", views["month"])

    second = st.columns(3)
    second[0].metric("Different visitors", len(first_seen))
    second[1].metric("Back after 7 days", came_back(7))
    second[2].metric("Back after 30 days", came_back(30))

    if uses_by_category:
        st.markdown("**Calculator uses by category**")
        lines = ["| Category | Uses |", "| --- | --- |"]
        for category, count in sorted(uses_by_category.items(), key=lambda kv: -kv[1]):
            lines.append(f"| {CATEGORY_NAMES.get(category, category)} | {count} |")
        st.markdown("\n".join(lines))
    else:
        st.caption("No calculation counted yet.")

    if uses_by_visitor:
        st.markdown("**How many times each visitor used it**")
        lines = ["| Visitor (random number) | Uses | First seen | Last seen |", "| --- | --- | --- | --- |"]
        for visitor, count in sorted(uses_by_visitor.items(), key=lambda kv: -kv[1])[:15]:
            lines.append(
                f"| `{visitor[:8]}…` | {count} | {first_seen[visitor]:%Y-%m-%d} | {last_seen[visitor]:%Y-%m-%d} |"
            )
        st.markdown("\n".join(lines))

    st.caption(
        f"{len(rows)} events in the last 400 days, read at {now:%Y-%m-%d %H:%M} Cairo time. "
        "The 7-day and 30-day lines stay at 0 until the site has been running that long. "
        "A visit is a page load, so a refresh counts again. "
        + (
            f"{unidentified} of those events had no browser id, so they are left out of the "
            "visitor and return counts. If that number keeps growing, the browser storage is "
            "not working: check that requirements.txt has streamlit-extras==1.6.0 and reboot the app."
            if unidentified
            else "Every event carried a browser id."
        )
    )
    if st.button("Read again", key="rp_owner_refresh"):
        _load_events.clear()
        st.rerun()


MARK = """
<svg width="30" height="30" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M14 4 H26 A2 2 0 0 1 28 6 V16 A2 2 0 0 1 26 18 H14 L5 11 Z"
        stroke="#17150F" stroke-width="1.5" stroke-linejoin="round"/>
  <circle cx="23.4" cy="8.6" r="1.35" fill="#17150F"/>
  <rect x="9.6" y="6.6" width="2" height="8.8" rx="1" fill="#B8901F"/>
  <rect x="13.2" y="6.6" width="2" height="8.8" rx="1" fill="#B8901F"/>
  <rect x="16.8" y="6.6" width="2" height="8.8" rx="1" fill="#B8901F"/>
</svg>
"""

CHANNEL = "https://www.youtube.com/@TheRealPrice-2027"

# --------------------------------------------------------------------------
# The published figures. One place, so nothing on screen drifts from its source.
# --------------------------------------------------------------------------

HOTEL_MEDIAN_FEE = 35.0          # $ per night, median resort fee
HOTEL_SHARE_OF_HOTELS = 0.07     # AHLA: about 7% of US hotels charge one

TICKET_FEE_SHARE = 0.2865        # NITO NY Oct 2025, primary market, share of face value
TICKET_FEE_EXAMPLE = (17.51, 69.70)

DELIVERY_TOTAL = 42.08           # NYC DCWP, Q4 2025 average order
DELIVERY_FOOD = 30.66
DELIVERY_FEES = 7.58
DELIVERY_COMMISSION = 6.40
DELIVERY_FEE_ON_FOOD = DELIVERY_FEES / DELIVERY_FOOD          # 24.7%
DELIVERY_FEE_ON_TOTAL = DELIVERY_FEES / DELIVERY_TOTAL        # 18.0%

AIR_EXCISE = 0.075               # federal domestic excise, on the base fare
AIR_SEGMENT_RATES = {2026: 5.30, 2027: 5.50}  # per domestic segment
AIR_TSA = 5.60                   # per one-way
AIR_PFC = 4.50                   # maximum per segment, capped at two each way


def air_segment_rate(year: int) -> tuple[float, int]:
    rate_year = max(rate_year for rate_year in AIR_SEGMENT_RATES if rate_year <= year)
    return AIR_SEGMENT_RATES[rate_year], rate_year


def money(value: float) -> str:
    """$1,234.50, and $1,234 when there are no cents."""
    if abs(value - round(value)) < 0.005:
        return f"${value:,.0f}"
    return f"${value:,.2f}"


def pct(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f}%"


# --------------------------------------------------------------------------
# The maths, one function per category. Each returns (headline, lines, source, honest)
# --------------------------------------------------------------------------


def calc_hotel(rate: float, nights: int):
    fee_per_night = HOTEL_MEDIAN_FEE
    fees = fee_per_night * nights
    room = rate * nights
    total = room + fees
    headline = f"+{money(fees)}"
    sub = f"{money(fee_per_night)} a night, on {nights} night{'s' if nights != 1 else ''}"
    lines = [
        f"The median resort fee in the US is <b>{money(HOTEL_MEDIAN_FEE)} a night</b>. "
        f"On {nights} night{'s' if nights != 1 else ''} that is {money(fees)}, on a {money(room)} room bill.",
        "Local hotel tax is usually charged on the fee as well as on the room, so the tax line grows with it.",
        f"Only about {pct(HOTEL_SHARE_OF_HOTELS, 0)} of US hotels charge a resort fee at all. "
        "Most bookings carry none. When one does, this is what the median looks like.",
    ]
    source = (
        "Median: NJSTravel's Resort Fee Report, checked 17 December 2026 (3,086 hotel websites "
        "in 66 US cities; 602 stated a fee or stated none). Share of hotels: the American Hotel "
        "and Lodging Association's own figure."
    )
    honest = "A survey median, not a quote for your booking."
    share = (
        f"The Real Price — hotel: {money(rate)} a night for {nights} night"
        f"{'s' if nights != 1 else ''}. Median resort fee adds {money(fees)} "
        f"({money(HOTEL_MEDIAN_FEE)} a night, NJSTravel, Dec 2026). Not a quote for my booking."
    )
    return headline, sub, total, lines, source, honest, share


def calc_ticket(face: float, tickets: int):
    fee_each = face * TICKET_FEE_SHARE
    fees = fee_each * tickets
    total = (face + fee_each) * tickets
    headline = f"+{money(fees)}"
    sub = f"{pct(TICKET_FEE_SHARE, 2)} of face value, on {tickets} ticket{'s' if tickets != 1 else ''}"
    ex_fee, ex_face = TICKET_FEE_EXAMPLE
    lines = [
        f"Fees average <b>{pct(TICKET_FEE_SHARE, 2)} of face value</b> on primary-market tickets in New York. ",
        f"A separate summary in the same report gives an average fee of <b>{money(ex_fee)}</b> on an average face value of <b>{money(ex_face)}</b>. "
        "Those are separate averages, not the arithmetic behind the 28.65% figure.",
        "The federal GAO found 27% on a 2018 sample of events, and 31% on resale. "
        "Resale platforms in the 2025 New York data average 38.95%.",
        "Cheaper tickets carry a higher share: tickets at $40 or less averaged 35.5%.",
        "Since 12 May 2025 the total price, fees included, has to be shown before you pay (16 CFR Part 464). "
        "The rule does not cap the fee.",
    ]
    source = (
        "NITO's New York ticketing report, October 2025 (primary market, average fee as a share "
        "of face value). Federal comparison: GAO-18-347, April 2018."
    )
    honest = "An average for New York, not a rule and not your checkout."
    share = (
        f"The Real Price — concert: {money(face)} face value x {tickets}. "
        f"Fees average {pct(TICKET_FEE_SHARE, 2)} of face, so about {money(fees)} on top "
        f"(NITO, New York, Oct 2025)."
    )
    return headline, sub, total, lines, source, honest, share


def calc_delivery(food: float):
    fees = food * DELIVERY_FEE_ON_FOOD
    total = food + fees
    headline = f"+{money(fees)}"
    sub = "in app fees, before tax and tip"
    lines = [
        f"On the average New York City delivery order in the last quarter of 2025, the customer paid "
        f"{money(DELIVERY_TOTAL)}: {money(DELIVERY_FOOD)} of food and <b>{money(DELIVERY_FEES)} in app fees</b>. "
        f"That is {pct(DELIVERY_FEE_ON_TOTAL, 0)} of every dollar paid.",
        f"As a share of the food itself those fees are {pct(DELIVERY_FEE_ON_FOOD, 1)}, which is the number "
        "applied here.",
        f"The restaurant paid the app another {money(DELIVERY_COMMISSION)} on that same order "
        f"({pct(DELIVERY_COMMISSION / DELIVERY_FOOD, 1)} of the food). That is not your money, and no "
        "receipt adds the two together.",
        "Sales tax and the tip sit on top of this and are not included.",
    ]
    source = (
        "NYC Department of Consumer and Worker Protection, Restaurant Delivery App Data, Q4 2025 "
        "averages across six apps. New York City only; no national figure is published."
    )
    honest = "One city's published averages, not what your next order will cost."
    share = (
        f"The Real Price — delivery: {money(food)} of food. App fees averaged {pct(DELIVERY_FEE_ON_FOOD, 1)} "
        f"of the food in NYC in Q4 2025, so about {money(fees)} on top (NYC DCWP)."
    )
    return headline, sub, total, lines, source, honest, share


def calc_air(paid: float, segments: int, year: int):
    segment_fee, rate_year = air_segment_rate(year)
    pfc = AIR_PFC * min(segments, 2)
    fixed = segment_fee * segments + AIR_TSA + pfc
    base = max((paid - fixed) / (1 + AIR_EXCISE), 0.0)
    excise = base * AIR_EXCISE
    inside = excise + fixed
    headline = f"{money(inside)}"
    sub = "U.S. domestic estimate of government charges inside the price you paid"
    lines = [
        f"Federal excise tax, 7.5% of the base fare: <b>{money(excise)}</b>.",
        f"Domestic segment fee, {money(segment_fee)} a segment ({rate_year} rate): {money(segment_fee * segments)}.",
        f"TSA security fee, one-way: {money(AIR_TSA)}.",
        f"Passenger facility charge: up to {money(AIR_PFC)} a segment, capped at two each way. This uses the maximum possible amount, {money(pfc)}; your actual charge may be lower or zero.",
        "By law the advertised price has to be the whole price, so these are already inside what you paid. "
        "Taxes are not the hidden part.",
        f"What is not in any published table is the seat fee. Bag fees came to $7.4bn in 2025, "
        f"2.9 cents of every dollar of airline revenue. Seat fees came to $12.4bn across five airlines "
        f"from 2018 to 2023.",
        "Neither of those is a share of your fare, so this app does not add them to your number.",
    ]
    source = (
        "2026 segment tax: IRS Form 720 instructions for 2026; 2027 rate: Revenue Procedure 26-35, section 3.48. "
        "TSA security fee and FAA PFC programme; 14 CFR 399.84(a). Bag and change fees: BTS release 26-43, 12 May 2026. "
        "Seat fees: Senate Permanent Subcommittee on Investigations, 26 November 2024."
    )
    honest = f"A U.S. domestic estimate using the {rate_year} segment-fee rate, not a prediction of your fees."
    share = (
        f"The Real Price — U.S. domestic air estimate: {money(paid)} paid, {segments} segment{'s' if segments != 1 else ''}. "
        f"About {money(inside)} of that is government charges, already inside the fare. "
        f"Seat and bag fees are outside and unpublished."
    )
    return headline, sub, inside, lines, source, honest, share


# --------------------------------------------------------------------------
# Inputs, with the URL able to carry a result so a link can be shared
# --------------------------------------------------------------------------

qp = st.query_params


def qp_str(key: str) -> str | None:
    value = qp.get(key)
    if isinstance(value, list):
        value = value[0] if value else None
    return value


CATEGORIES = [
    "Hotel night (resort fee)",
    "Concert ticket (fees)",
    "Food delivery order (app fees)",
    "Airline ticket (taxes and fees)",
]
KEYS = {"hotel": 0, "ticket": 1, "delivery": 2, "air": 3}

preset_key = qp_str("c") or "hotel"
preset_index = KEYS.get(preset_key, 0)

try:
    preset_a = float(qp_str("a")) if qp_str("a") else None
except (TypeError, ValueError):
    preset_a = None
try:
    preset_b = float(qp_str("b")) if qp_str("b") else None
except (TypeError, ValueError):
    preset_b = None

# --------------------------------------------------------------------------
# Header
# --------------------------------------------------------------------------

st.markdown(
    f"""
    <div class="rp-head">{MARK}<div class="rp-word">The Real Price</div></div>
    <div class="rp-tag">What things really cost, and why.</div>
    <h1 class="rp-title">What lands on top of the price.</h1>
    <p class="rp-lede">Pick what you are buying and put in the price you were shown. The app applies the
    average or median that a named source published, and shows you the arithmetic. Every figure is
    labelled and sourced. None of them is your bill.</p>
    """,
    unsafe_allow_html=True,
)

category = st.selectbox("What are you buying?", CATEGORIES, index=preset_index)

result = None

if category == CATEGORIES[0]:
    rate = st.number_input(
        "Room rate per night, before tax and fees", min_value=0.0, step=10.0, format="%.2f",
        value=preset_a if preset_a is not None else None, placeholder="e.g. 180",
    )
    nights = st.number_input(
        "Nights", min_value=1, max_value=30, step=1,
        value=int(preset_b) if preset_b else 1,
    )
    if rate:
        result = calc_hotel(float(rate), int(nights))
        result += ({"c": "hotel", "a": rate, "b": nights},)

elif category == CATEGORIES[1]:
    face = st.number_input(
        "Face value per ticket, before fees", min_value=0.0, step=5.0, format="%.2f",
        value=preset_a if preset_a is not None else None, placeholder="e.g. 85",
    )
    tickets = st.number_input(
        "Tickets", min_value=1, max_value=12, step=1,
        value=int(preset_b) if preset_b else 1,
    )
    if face:
        result = calc_ticket(float(face), int(tickets))
        result += ({"c": "ticket", "a": face, "b": tickets},)

elif category == CATEGORIES[2]:
    food = st.number_input(
        "Food subtotal, before fees and tip", min_value=0.0, step=5.0, format="%.2f",
        value=preset_a if preset_a is not None else None, placeholder="e.g. 28",
    )
    if food:
        result = calc_delivery(float(food))
        result += ({"c": "delivery", "a": food, "b": 0},)

else:
    paid = st.number_input(
        "What you paid for the ticket, all-in", min_value=0.0, step=10.0, format="%.2f",
        value=preset_a if preset_a is not None else None, placeholder="e.g. 320",
    )
    segments = st.number_input(
        "Segments on the trip, one way (1 for a direct flight)", min_value=1, max_value=4, step=1,
        value=int(preset_b) if preset_b else 1,
    )
    if paid:
        result = calc_air(float(paid), int(segments), datetime.now(ZoneInfo("America/New_York")).year)
        result += ({"c": "air", "a": paid, "b": segments},)

# --------------------------------------------------------------------------
# Result
# --------------------------------------------------------------------------

if result:
    headline, sub, total, lines, source, honest, share, params = result
    is_air = params["c"] == "air"
    _used(params["c"], params["a"], params["b"])
    big, big_note = headline, sub
    total_html = "" if is_air else f'<div class="rp-total">Price plus fees: {money(total)}</div>'

    bullets = "".join(f"<li>{line}</li>" for line in lines)
    st.markdown(
        f"""
        <div class="rp-card">
          <div class="rp-eyebrow">{'U.S. domestic estimate: charges inside the fare' if is_air else 'What the published figure puts on top'}</div>
          <div class="rp-big gold">{big}</div>
          <div class="rp-sub">{big_note}</div>
          {total_html}
          <ul class="rp-lines">{bullets}</ul>
          <div class="rp-source">{source}</div>
        </div>
        <div class="rp-honest">{honest}</div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown('<div class="rp-rule"></div>', unsafe_allow_html=True)
    st.markdown("**Copy your numbers**")
    st.caption("Tap the copy icon, then paste it wherever you are talking about this.")
    st.code(share, language=None)

    # A link that reopens this exact result.
    try:
        host = st.context.headers.get("Host", "")
    except Exception:
        host = ""
    if host and "localhost" not in host and "127.0.0.1" not in host:
        link = f"https://{host}/?c={params['c']}&a={params['a']}&b={params['b']}"
        st.caption(f"Or share the link to this result: {link}")
else:
    st.markdown(
        '<div class="rp-honest">Put in a price above and the maths appears here.</div>',
        unsafe_allow_html=True,
    )

# --------------------------------------------------------------------------
# Fallback: your own percentage
# --------------------------------------------------------------------------

st.markdown('<div class="rp-rule"></div>', unsafe_allow_html=True)
with st.expander("Not one of these? Use your own percentage"):
    st.caption(
        "If your bill is something else, put in the price and the percentage you were charged. "
        "This one has no source: the percentage is yours."
    )
    price = st.number_input("Price", min_value=0.0, step=10.0, format="%.2f", key="fb_price", placeholder="e.g. 200")
    rate_pct = st.number_input(
        "Percentage added", min_value=0.0, max_value=500.0, step=0.5, format="%.1f", key="fb_pct", placeholder="e.g. 12.5"
    )
    if price and rate_pct:
        fee = price * rate_pct / 100
        _used("custom", price, rate_pct)
        st.markdown(
            f"""
            <div class="rp-card">
              <div class="rp-eyebrow">Your percentage, applied</div>
              <div class="rp-big gold">+{money(fee)}</div>
              <div class="rp-sub">{rate_pct:.1f}% of {money(price)}</div>
              <div class="rp-total">Price plus fees: {money(price + fee)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.code(
            f"The Real Price — {money(price)} with {rate_pct:.1f}% added is {money(price + fee)} "
            f"({money(fee)} on top).",
            language=None,
        )

# --------------------------------------------------------------------------
# Footer: quiet pointer to the channel
# --------------------------------------------------------------------------

st.markdown('<div class="rp-rule"></div>', unsafe_allow_html=True)
st.markdown(
    f"""
    <div class="rp-foot">
      The Real Price breaks down what things actually cost, and why. A new film every day at 16:00 Cairo.
      <br>Follow the money: <a href="{CHANNEL}" target="_blank">youtube.com/@TheRealPrice-2027</a>
      <br><br>
      Every number here comes from a named public source, and every one of them is an average, a median or a
      published total. Your bill will be its own.
      <br><br>
      Anonymous counting only: page loads and calculations, no names, no emails, no IP addresses. One random
      number is kept in your browser so a return visit is counted once.
    </div>
    """,
    unsafe_allow_html=True,
)

# --------------------------------------------------------------------------
# The counts, for the owner only: add ?owner=1 to the address.
# --------------------------------------------------------------------------

if OWNER_MODE:
    _owner_view()
