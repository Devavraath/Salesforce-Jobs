"""Normalization of locations, experience, salary, titles and company names.

Every parser is conservative: if a value can't be read with confidence it is
left as None rather than guessed.
"""
from __future__ import annotations

import re
import unicodedata

# --------------------------------------------------------------------------
# Locations
# --------------------------------------------------------------------------
# alias -> canonical city
CITY_ALIASES: dict[str, str] = {
    "bangalore": "Bengaluru", "bengaluru": "Bengaluru", "bengalooru": "Bengaluru",
    "hyderabad": "Hyderabad", "secunderabad": "Hyderabad",
    "chennai": "Chennai", "madras": "Chennai",
    "pune": "Pune",
    "mumbai": "Mumbai", "bombay": "Mumbai", "navi mumbai": "Navi Mumbai", "thane": "Thane",
    "gurgaon": "Gurugram", "gurugram": "Gurugram",
    "noida": "Noida", "greater noida": "Noida",
    "new delhi": "Delhi", "delhi": "Delhi",
    "ghaziabad": "Ghaziabad", "faridabad": "Faridabad",
    "kolkata": "Kolkata", "calcutta": "Kolkata",
    "ahmedabad": "Ahmedabad", "gandhinagar": "Gandhinagar",
    "jaipur": "Jaipur",
    "kochi": "Kochi", "cochin": "Kochi",
    "trivandrum": "Thiruvananthapuram", "thiruvananthapuram": "Thiruvananthapuram",
    "coimbatore": "Coimbatore",
    "chandigarh": "Chandigarh", "mohali": "Mohali", "panchkula": "Panchkula",
    "indore": "Indore", "nagpur": "Nagpur", "bhubaneswar": "Bhubaneswar",
    "mysore": "Mysuru", "mysuru": "Mysuru",
    "mangalore": "Mangaluru", "mangaluru": "Mangaluru",
    "visakhapatnam": "Visakhapatnam", "vizag": "Visakhapatnam",
    "vadodara": "Vadodara", "baroda": "Vadodara",
    "lucknow": "Lucknow", "bhopal": "Bhopal", "surat": "Surat",
    "nashik": "Nashik", "madurai": "Madurai", "vijayawada": "Vijayawada",
    "dehradun": "Dehradun", "goa": "Goa", "ludhiana": "Ludhiana",
    "hubli": "Hubballi", "hubballi": "Hubballi", "kolhapur": "Kolhapur",
    "tiruchirappalli": "Tiruchirappalli", "trichy": "Tiruchirappalli",
    "salem": "Salem", "patna": "Patna", "ranchi": "Ranchi", "raipur": "Raipur",
    "guwahati": "Guwahati", "jodhpur": "Jodhpur", "udaipur": "Udaipur",
}
NCR = {"Delhi", "Gurugram", "Noida", "Ghaziabad", "Faridabad"}
MMR = {"Mumbai", "Navi Mumbai", "Thane"}

STATES = {
    "karnataka", "telangana", "tamil nadu", "maharashtra", "haryana", "uttar pradesh",
    "west bengal", "gujarat", "rajasthan", "kerala", "punjab", "madhya pradesh",
    "odisha", "andhra pradesh", "delhi ncr", "goa", "uttarakhand", "bihar",
    "jharkhand", "chhattisgarh", "assam",
}

_REMOTE_RE = re.compile(r"\b(remote|work from home|wfh|anywhere in india)\b", re.I)
_HYBRID_RE = re.compile(r"\bhybrid\b", re.I)
_INDIA_RE = re.compile(r"\b(india|ind)\b", re.I)
_FOREIGN_RE = re.compile(
    r"\b(usa|united states|u\.s\.|uk|united kingdom|england|canada|australia|singapore|"
    r"germany|france|ireland|netherlands|spain|poland|japan|uae|dubai|pakistan|"
    r"bangladesh|sri lanka|philippines|mexico|brazil|oregon|massachusetts|ohio|virginia|"
    r"texas|california|new york|illinois|georgia|florida|tennessee|missouri)\b", re.I)


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def cities_from_text(text: str) -> list[str]:
    """Return canonical Indian cities mentioned in a location string (ordered, unique)."""
    t = " " + re.sub(r"[^a-z ]+", " ", _strip_accents(text).lower()) + " "
    found: list[tuple[int, str]] = []
    # longest aliases first so "navi mumbai" beats "mumbai", "new delhi" beats "delhi"
    for alias in sorted(CITY_ALIASES, key=len, reverse=True):
        idx = t.find(f" {alias} ")
        if idx >= 0:
            city = CITY_ALIASES[alias]
            if not any(city == c for _, c in found):
                found.append((idx, city))
            t = t.replace(f" {alias} ", " " * (len(alias) + 2))
    return [c for _, c in sorted(found)]


def parse_locations(raw_locations: list[str]) -> dict:
    """Normalize a posting's raw location strings.

    Returns {"cities": [...], "is_remote": bool, "is_hybrid": bool,
             "in_india": True/False/None, "region": str|None}
    in_india is None when nothing in the text identifies the country.
    """
    cities: list[str] = []
    is_remote = is_hybrid = False
    in_india: bool | None = None
    for loc in raw_locations:
        if not loc:
            continue
        if _FOREIGN_RE.search(loc) and not _INDIA_RE.search(loc):
            continue  # e.g. "Salem, Oregon, USA" must not become Salem, India
        for c in cities_from_text(loc):
            if c not in cities:
                cities.append(c)
        if _REMOTE_RE.search(loc):
            is_remote = True
        if _HYBRID_RE.search(loc):
            is_hybrid = True
        low = loc.lower()
        if _INDIA_RE.search(loc) or any(s in low for s in STATES):
            in_india = True
    if cities:
        in_india = True
    region = None
    if cities and all(c in NCR for c in cities):
        region = "Delhi NCR"
    elif cities and all(c in MMR for c in cities):
        region = "Mumbai Metropolitan"
    return {"cities": cities, "is_remote": is_remote, "is_hybrid": is_hybrid,
            "in_india": in_india, "region": region}


# --------------------------------------------------------------------------
# Experience
# --------------------------------------------------------------------------
_NUM = r"(\d{1,2}(?:\.\d)?)"
_YRS = r"(?:\+\s*)?(?:years?|yrs?|yoe)"
_EXP_PATTERNS: list[tuple[re.Pattern, str]] = [
    # "3-5 years", "3 to 5 yrs", "3 – 5+ years"
    (re.compile(rf"{_NUM}\s*(?:-|–|—|to)\s*{_NUM}\s*\+?\s*{_YRS}", re.I), "range"),
    # "5+ years", "5 + yrs"
    (re.compile(rf"{_NUM}\s*\+\s*(?:years?|yrs?)", re.I), "min"),
    # "minimum 4 years", "at least 4 years", "min. of 4 years"
    (re.compile(rf"(?:minimum|min\.?|at\s+least)\s*(?:of\s*)?{_NUM}\s*{_YRS}", re.I), "min"),
    # "4 years of experience", "4 yrs experience", "4 years' experience"
    (re.compile(rf"{_NUM}\s*{_YRS}'?\s*(?:of\s+)?(?:relevant\s+|hands[- ]on\s+|overall\s+|total\s+|it\s+)?(?:work\s+)?exp", re.I), "exact"),
    # "experience: 3-6 years" handled by range; "exp 4 yrs"
    (re.compile(rf"exp(?:erience)?\s*[:\-]?\s*{_NUM}\s*{_YRS}", re.I), "exact"),
]


def _experience_matches(text: str) -> list[tuple[float, float | None]]:
    found: list[tuple[float, float | None]] = []
    taken: list[tuple[int, int]] = []
    for pat, kind in _EXP_PATTERNS:
        for m in pat.finditer(text):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue   # overlapping a more specific earlier match
            if kind == "range":
                lo, hi = float(m.group(1)), float(m.group(2))
                if lo > hi or hi > 40:
                    continue
                found.append((lo, hi))
            else:
                val = float(m.group(1))
                if val > 40:
                    continue
                found.append((val, None) if kind == "min" else (val, val))
            taken.append((m.start(), m.end()))
    return found


def parse_experience(title: str = "", description: str = "") -> tuple[float | None, float | None]:
    """Required years of experience as (min, max); max None = open-ended ("5+ years").

    A value in the title wins. In the description, postings often list a skill-specific
    requirement next to the overall one ("6+ years overall, 2+ years Health Cloud"),
    so the largest stated minimum is taken as the job's requirement. Patterns need an
    experience keyword or a range/plus form, so "25 years of excellence" is ignored.
    """
    for text, pick_largest in ((title, False), (description, True)):
        if not text:
            continue
        found = _experience_matches(text)
        if found:
            return max(found, key=lambda x: x[0]) if pick_largest else found[0]
    return None, None


def experience_band(exp_min: float | None) -> str:
    if exp_min is None:
        return "Not stated"
    if exp_min < 2:
        return "0-2 yrs"
    if exp_min < 5:
        return "2-5 yrs"
    if exp_min < 8:
        return "5-8 yrs"
    if exp_min < 12:
        return "8-12 yrs"
    return "12+ yrs"


# --------------------------------------------------------------------------
# Salary (India, annual INR; dashboard shows LPA)
# --------------------------------------------------------------------------
LAKH = 100_000
_LPA_RANGE = re.compile(
    r"(?:₹|inr|rs\.?)?\s*(\d{1,3}(?:\.\d{1,2})?)\s*(?:-|–|to)\s*(\d{1,3}(?:\.\d{1,2})?)\s*"
    r"(?:lpa|lakhs?|lacs?|l\b)(?:\s*(?:per\s+annum|p\.?a\.?|/\s*annum|a\s+year))?",
    re.I,
)
_LPA_SINGLE = re.compile(r"(?:₹|inr|rs\.?)\s*(\d{1,3}(?:\.\d{1,2})?)\s*(?:lpa|lakhs?|lacs?)\b", re.I)
_RUPEE_RANGE = re.compile(
    r"(?:₹|inr|rs\.?)\s*([\d,]{6,12})\s*(?:-|–|to)\s*(?:₹|inr|rs\.?)?\s*([\d,]{6,12})"
    r"(?:\s*(per\s+annum|p\.?a\.?|/\s*year|a\s+year|annually|per\s+month|/\s*month|p\.?m\.?))?",
    re.I,
)
MIN_PLAUSIBLE_LPA = 1.0
MAX_PLAUSIBLE_LPA = 200.0


def _plausible(lo_inr: float, hi_inr: float) -> bool:
    return (MIN_PLAUSIBLE_LPA * LAKH <= lo_inr <= hi_inr <= MAX_PLAUSIBLE_LPA * LAKH)


def parse_salary(text: str) -> tuple[float | None, float | None]:
    """Parse an employer-stated salary from text. Returns annual INR (min, max)."""
    if not text:
        return None, None
    m = _LPA_RANGE.search(text)
    if m:
        lo, hi = float(m.group(1)) * LAKH, float(m.group(2)) * LAKH
        if _plausible(lo, hi):
            return lo, hi
    m = _RUPEE_RANGE.search(text)
    if m:
        lo = float(m.group(1).replace(",", ""))
        hi = float(m.group(2).replace(",", ""))
        period = (m.group(3) or "").lower()
        if "month" in period or period.startswith("p.m") or period == "pm":
            lo, hi = lo * 12, hi * 12
        if _plausible(lo, hi):
            return lo, hi
    m = _LPA_SINGLE.search(text)
    if m:
        v = float(m.group(1)) * LAKH
        if _plausible(v, v):
            return v, v
    return None, None


# --------------------------------------------------------------------------
# Titles & companies (for de-duplication)
# --------------------------------------------------------------------------
_TITLE_NOISE = re.compile(
    r"\b(urgent(ly)?|hiring|immediate(ly)?|joiners?|opening|wanted|required|"
    r"job|vacancy|for|in|at|with|and|the|a|an|role)\b", re.I)
_TITLE_SYNONYMS = [
    (re.compile(r"\bsr\.?\b", re.I), "senior"),
    (re.compile(r"\bjr\.?\b", re.I), "junior"),
    (re.compile(r"\bsfdc\b", re.I), "salesforce"),
    (re.compile(r"\bdev\b", re.I), "developer"),
    (re.compile(r"\badmin\b", re.I), "administrator"),
    (re.compile(r"\bmgr\b", re.I), "manager"),
    (re.compile(r"\bconsultant\s*-\s*", re.I), "consultant "),
]


def normalize_title(title: str) -> str:
    t = _strip_accents(title).lower()
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)       # drop bracketed noise (locations, req ids)
    for pat, rep in _TITLE_SYNONYMS:
        t = pat.sub(rep, t)
    t = _TITLE_NOISE.sub(" ", t)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return " ".join(sorted(set(t.split())))      # order-insensitive token set


_COMPANY_SUFFIX = re.compile(
    r"\b(private|pvt|limited|ltd|llp|llc|inc|incorporated|corp|corporation|"
    r"technologies|technology|solutions|services|consulting|global|india|"
    r"co|company|group|plc|gmbh|software|systems|it)\b\.?", re.I)

COMPANY_CANON = {
    "tata consultancy": "TCS", "tcs": "TCS",
    "hcl": "HCLTech", "hcltech": "HCLTech",
    "ltimindtree": "LTIMindtree", "lti mindtree": "LTIMindtree",
    "ntt data": "NTT DATA",
    "pricewaterhousecoopers": "PwC", "pwc": "PwC",
    "ernst young": "EY", "ey": "EY", "ey gds": "EY",
    "deloitte": "Deloitte", "deloitte usi": "Deloitte",
    "salesforce": "Salesforce", "salesforce com": "Salesforce",
    "tech mahindra": "Tech Mahindra", "ibm": "IBM",
}


def normalize_company(name: str) -> str:
    """Key used for de-duplication (lowercase, legal suffixes stripped)."""
    n = _strip_accents(name or "").lower().replace("&", " ")
    n = _COMPANY_SUFFIX.sub(" ", n)
    n = re.sub(r"[^a-z0-9 ]+", " ", n)
    n = " ".join(n.split())
    canon = COMPANY_CANON.get(n)
    return (canon or n).lower()


def display_company(name: str) -> str:
    """Human-friendly company name for the dashboard."""
    key = normalize_company(name)
    for canon in COMPANY_CANON.values():
        if canon.lower() == key:
            return canon
    return (name or "").strip()
