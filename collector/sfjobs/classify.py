"""Decide whether a posting is a Salesforce-skill job, and tag role + products.

Inclusion rules (see README "What counts as a Salesforce job"):
  * TITLE match  - the title names Salesforce or a Salesforce product/skill.
  * TECH match   - the description asks for hands-on Salesforce platform skills
                   (Apex, LWC, SOQL, Visualforce, Salesforce Admin/Developer/...).
  * A mere CRM mention ("experience using Salesforce CRM") in a sales/HR/finance
    role is NOT a Salesforce job.
MuleSoft-only roles are included and tagged is_mulesoft (user decision).
Tableau-only and Slack-only roles are excluded.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# --- product / skill vocabulary ------------------------------------------
PRODUCTS: dict[str, re.Pattern] = {
    "Sales Cloud": re.compile(r"\bsales\s*cloud\b", re.I),
    "Service Cloud": re.compile(r"\bservice\s*cloud\b|\bfield\s+service\s+(lightning|cloud)\b|\bFSL\b", re.I),
    "Experience Cloud": re.compile(r"\b(experience|community)\s*cloud\b", re.I),
    "Marketing Cloud": re.compile(r"\bmarketing\s*cloud\b|\bSFMC\b|\bexacttarget\b|\bAMPscript\b", re.I),
    "Account Engagement (Pardot)": re.compile(r"\bpardot\b|\baccount\s+engagement\b", re.I),
    "Commerce Cloud": re.compile(r"\bcommerce\s*cloud\b|\bSFCC\b|\bdemandware\b|\bB2C\s+commerce\b", re.I),
    "CPQ / Revenue Cloud": re.compile(r"\bCPQ\b|\brevenue\s*cloud\b|\brevenue\s+lifecycle\s+management\b|\bsteelbrick\b|\bbilling\s+cloud\b", re.I),
    "Data Cloud": re.compile(r"\bdata\s*cloud\b|\bdata\s*360\b|\bCDP\b(?=.*salesforce)|\bgenie\b(?=.*salesforce)", re.I),
    "Agentforce / Einstein": re.compile(r"\bagentforce\b|\beinstein\s+(gpt|copilot|analytics|bots?|ai)\b", re.I),
    "Industries / OmniStudio": re.compile(
        r"\bomnistudio\b|\bvlocity\b|\bomniscript\b|\b(financial\s+services|health|manufacturing|"
        r"communications|public\s+sector|energy\s*&?\s*utilities|consumer\s+goods|automotive)\s+cloud\b", re.I),
    "Nonprofit / Education Cloud": re.compile(r"\b(nonprofit|education)\s+cloud\b|\bNPSP\b|\bEDA\b", re.I),
    "CRM Analytics": re.compile(r"\b(tableau\s+crm|crm\s+analytics|einstein\s+analytics)\b", re.I),
    "Field Service": re.compile(r"\bfield\s+service\s+lightning\b", re.I),
    "Heroku": re.compile(r"\bheroku\b", re.I),
    "Veeva CRM": re.compile(r"\bveeva\s+crm\b", re.I),
    "MuleSoft": re.compile(r"\bmule\s*soft\b|\bmule\s*4\b|\banypoint\b|\bdataweave\b", re.I),
}

SALESFORCE_WORD = re.compile(r"\bsales\s*force(?:\.com)?\b|\bSFDC\b", re.I)
# "sales force" meaning a team of salespeople
SALES_TEAM_PHRASE = re.compile(
    r"\b(field|direct|our|the|your|a|large|national|pharma(ceutical)?|medical)\s+sales\s+force\b|"
    r"\bsales\s+force\s+(effectiveness|automation\s+team|management\s+of|of\s+\d+)", re.I)

TECH_SKILLS = re.compile(
    r"\bapex\b(?!\s+(court|body|bank|legends|predator))|\bLWC\b|\blightning\s+web\s+components?\b|"
    r"\bvisualforce\b|\bSOQL\b|\bSOSL\b|\baura\s+components?\b|\bsalesforce\s+lightning\b|"
    r"\b(salesforce|sfdc)\s+(admin(istrator|istration)?|developer|development|consultant|architect|"
    r"configuration|platform|implementation|integration|customi[sz]ation|cpq|crm\s+(developer|consultant|admin))\b|"
    r"\bplatform\s+developer\s+(i|ii|1|2)\b|\bsalesforce\s+certifi(ed|cation)\b|"
    r"\bcopado\b|\bgearset\b|\bflow\s+builder\b|\bprocess\s+builder\b|\bsfdx\b|\bsalesforce\s+dx\b|"
    r"\bsalesforce\s+(functional\s+|technical\s+|automation\s+|qa\s+)?(tester|testing|qa|lead|manager|"
    r"specialist|analyst|engineer|devops|release\s+manager)\b",
    re.I)

# A skills line that leads with Salesforce/MuleSoft ("Must have skills : Salesforce Data 360").
REQUIRED_SKILL = re.compile(
    r"\b(must[- ]?have|mandatory|primary|required|key|core)\s+skills?\s*(set)?\s*[:\-–]?\s*"
    r"(\S+\s+){0,3}?(sales\s*force|sfdc|mule\s*soft|vlocity|omnistudio|apex)\b", re.I)
# MuleSoft named as the job's own skill/title inside the description.
MULESOFT_JOB = re.compile(
    r"\b(job\s+title|role|position)\s*[:\-–]?\s*(\S+\s+){0,3}?mule\s*soft\b|\bmule\s*soft\s+(developer|architect|"
    r"consultant|engineer|integration\s+(developer|engineer))\b|\banypoint\s+platform\b|\bdataweave\b|\bmule\s*4\b", re.I)

OTHER_PLATFORMS = re.compile(
    r"\b(sap|oracle|workday|servicenow|dynamics\s*365|ms\s+dynamics|microsoft\s+dynamics|hubspot|zoho|"
    r"siebel|pega|appian|outsystems|sharepoint|power\s+(apps|platform|bi)|guidewire|duck\s*creek|"
    r"thingworx|sitecore|adobe\s+experience|aem|tableau|snowflake|databricks|unity|jira|netsuite)\b", re.I)


def _sf_mentions(text: str) -> int:
    return len(SALESFORCE_WORD.findall(text)) + len(re.findall(r"\b(apex|lwc|visualforce|soql|vlocity|omnistudio)\b", text, re.I))


# Titles that, without a SF-specific title word, are business roles that merely use the CRM.
BUSINESS_ROLE_TITLE = re.compile(
    r"\b(sales|account\s+(executive|manager)|business\s+development|inside\s+sales|bdr|sdr|"
    r"recruiter|talent\s+acquisition|hr\b|human\s+resources|marketing\s+(executive|manager|specialist)|"
    r"customer\s+success\s+manager|finance|accountant|telecaller|tele\s*sales)\b", re.I)

TITLE_SF_TERMS = re.compile(
    r"\bsales\s*force\b|\bSFDC\b|\bapex\b|\bLWC\b|\bvisualforce\b|\bvlocity\b|\bomnistudio\b|"
    r"\bpardot\b|\bSFMC\b|\bmarketing\s+cloud\b|\bservice\s+cloud\b|\bsales\s+cloud\b|"
    r"\bcommerce\s+cloud\b|\bSFCC\b|\bCPQ\b|\bagentforce\b|\bdata\s+cloud\b|\bmule\s*soft\b|"
    r"\banypoint\b|\bveeva\s+crm\b|\bcopado\b", re.I)

# Things that look like Salesforce matches but aren't:
OTHER_CPQ = re.compile(r"\b(oracle|sap|pros|conga|dealhub|apttus)\s+cpq\b", re.I)
OTHER_MARKETING_CLOUD = re.compile(r"\b(oracle|adobe|sap)\s+marketing\s+cloud\b", re.I)
OTHER_COMMERCE_CLOUD = re.compile(r"\b(sap|oracle|adobe)\s+commerce\s+cloud\b", re.I)
TABLEAU_ONLY = re.compile(r"\btableau\b", re.I)
SLACK_ONLY = re.compile(r"\bslack\b", re.I)

# --- role taxonomy (first match wins, order matters) ------------------------
ROLES: list[tuple[str, re.Pattern]] = [
    ("Architect", re.compile(r"\barchitect\b", re.I)),
    ("Manager / Delivery Lead", re.compile(
        r"\b(manager|director|head|vp|vice\s+president|practice\s+lead|delivery\s+lead|"
        r"program\s+lead|engagement\s+lead|project\s+manager|scrum\s+master)\b", re.I)),
    ("Technical Lead", re.compile(r"\b(tech(nical)?\s+lead|team\s+lead|lead\s+(developer|engineer)|principal)\b", re.I)),
    ("QA / Test", re.compile(r"\b(qa|quality|test(er|ing)?|automation\s+test|sdet)\b", re.I)),
    ("Business Analyst", re.compile(r"\b(business\s+analyst|\bBA\b|product\s+owner|functional\s+analyst)\b", re.I)),
    ("Administrator", re.compile(r"\badmin(istrator)?\b", re.I)),
    ("Consultant", re.compile(r"\b(consultant|functional|solution\s+engineer|pre[- ]?sales)\b", re.I)),
    ("Developer / Engineer", re.compile(r"\b(developer|engineer|engineering|programmer|dev|coder|apex|lwc|sde|smts|lmts|mts)\b", re.I)),
    ("Support / Operations", re.compile(r"\b(support|operations|ops|release|devops|analyst)\b", re.I)),
    ("Intern / Trainee", re.compile(r"\b(intern|trainee|fresher|graduate)\b", re.I)),
]

SENIORITY: list[tuple[str, re.Pattern]] = [
    ("Intern / Fresher", re.compile(r"\b(intern|trainee|fresher|graduate|entry[- ]level)\b", re.I)),
    ("Junior", re.compile(r"\b(junior|jr\.?|associate)\b", re.I)),
    ("Senior", re.compile(r"\b(senior|sr\.?|lead|principal|staff|manager|architect|head|director)\b", re.I)),
]


@dataclass
class Classification:
    is_salesforce: bool
    match_reason: str            # "title", "tech-skills", or why it was rejected
    role: str = "Other"
    seniority: str = "Mid"
    products: list[str] = field(default_factory=list)
    is_mulesoft: bool = False    # MuleSoft-only role (no other Salesforce signal)


def _products(text: str) -> list[str]:
    found = [name for name, pat in PRODUCTS.items() if pat.search(text)]
    if "Marketing Cloud" in found and OTHER_MARKETING_CLOUD.search(text) and not re.search(
            r"salesforce\s+marketing\s+cloud|\bSFMC\b", text, re.I):
        found.remove("Marketing Cloud")
    if "CPQ / Revenue Cloud" in found and OTHER_CPQ.search(text) and not re.search(
            r"salesforce\s+cpq|revenue\s+cloud", text, re.I):
        found.remove("CPQ / Revenue Cloud")
    if "Commerce Cloud" in found and OTHER_COMMERCE_CLOUD.search(text) and not re.search(
            r"salesforce\s+commerce\s+cloud|\bSFCC\b|\bB2C\s+commerce\b", text, re.I):
        found.remove("Commerce Cloud")
    return found


def classify(title: str, description: str) -> Classification:
    title = title or ""
    description = description or ""
    title_clean = SALES_TEAM_PHRASE.sub(" ", title)
    desc_clean = SALES_TEAM_PHRASE.sub(" ", description)
    full = f"{title_clean}\n{desc_clean}"

    title_hit = bool(TITLE_SF_TERMS.search(title_clean))
    # Generic CPQ / Marketing Cloud / Commerce Cloud titles need Salesforce context
    if title_hit and not SALESFORCE_WORD.search(title_clean):
        if (OTHER_CPQ.search(full) or OTHER_MARKETING_CLOUD.search(full)
                or OTHER_COMMERCE_CLOUD.search(full)) and not SALESFORCE_WORD.search(desc_clean):
            title_hit = False
        elif re.fullmatch(r".*\bCPQ\b.*", title_clean, re.I) and not (
                SALESFORCE_WORD.search(desc_clean) or re.search(r"revenue\s+cloud", desc_clean, re.I)):
            title_hit = False
        elif re.search(r"\bapex\b", title_clean, re.I) and not SALESFORCE_WORD.search(full):
            title_hit = False

    tech_hit = bool(TECH_SKILLS.search(full)) and bool(SALESFORCE_WORD.search(full) or
                                                       re.search(r"\b(apex|lwc|visualforce|soql)\b", full, re.I))

    products = _products(full)
    mulesoft = "MuleSoft" in products
    sf_signal = bool(SALESFORCE_WORD.search(full)) or any(p != "MuleSoft" for p in products)

    business = bool(BUSINESS_ROLE_TITLE.search(title_clean))
    # "Senior Marketing Specialist (CRM/Salesforce Practice)": a business role that merely
    # sits in a Salesforce practice/team is not a Salesforce-skill job.
    if title_hit and business and re.search(
            r"\b(sales\s*force|sfdc)\s+(practice|team|division|unit|business\s+unit|ecosystem)\b",
            title_clean, re.I) and not tech_hit:
        return Classification(False, "business-role-in-sf-practice")
    if title_hit:
        reason = "title"
    elif tech_hit and not business and _sf_mentions(desc_clean) <= 1 and \
            len({m.group(0).lower() for m in OTHER_PLATFORMS.finditer(desc_clean)}) >= 2:
        # e.g. "SAP, Oracle, Workday, Salesforce Administration (3+ yrs)" in a generic list
        return Classification(False, "minor-mention")
    elif tech_hit and not business:
        reason = "tech-skills"
    elif REQUIRED_SKILL.search(desc_clean) and not business:
        reason = "required-skill"
    elif mulesoft and re.search(r"\bmule\s*soft\b|\banypoint\b", title_clean, re.I):
        reason = "title"
    elif mulesoft and MULESOFT_JOB.search(desc_clean) and not business:
        reason = "mulesoft-skills"
    else:
        if SALESFORCE_WORD.search(full):
            why = "crm-mention-only" if BUSINESS_ROLE_TITLE.search(title_clean) else "no-tech-skills"
        else:
            why = "no-salesforce-signal"
        return Classification(False, why)

    # Tableau-only / Slack-only roles are out of scope (user decision)
    if (TABLEAU_ONLY.search(title_clean) or SLACK_ONLY.search(title_clean)) and not re.search(
            r"\bsales\s*force\b|\bSFDC\b|crm\s+analytics|tableau\s+crm", title_clean, re.I):
        return Classification(False, "tableau-or-slack-only")

    role = next((name for name, pat in ROLES if pat.search(title_clean)), "Other")
    seniority = next((name for name, pat in SENIORITY if pat.search(title_clean)), "Mid")
    is_mulesoft_only = mulesoft and not (
        re.search(r"\bsales\s*force\b|\bSFDC\b", title_clean, re.I) or
        (sf_signal and TECH_SKILLS.search(full) and not re.search(r"\bmule", title_clean, re.I)))
    return Classification(True, reason, role, seniority, products, is_mulesoft_only)
