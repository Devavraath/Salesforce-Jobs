from sfjobs.normalize import (parse_experience, parse_locations, parse_salary,
                              normalize_title, normalize_company, experience_band)

def test_experience_range_and_plus():
    assert parse_experience("Salesforce Developer (3-5 years)") == (3, 5)
    assert parse_experience("", "We need 5+ years of Apex experience") == (5, None)
    assert parse_experience("", "Minimum of 4 years in Salesforce") == (4, None)
    assert parse_experience("", "4 years of relevant experience required") == (4, 4)
    assert parse_experience("", "Experience: 6 to 9 yrs") == (6, 9)

def test_experience_ignores_noise():
    assert parse_experience("", "Celebrating 25 years of excellence") == (None, None)
    assert parse_experience("", "Founded 120 years ago") == (None, None)

def test_title_experience_wins_over_description():
    assert parse_experience("SFDC Dev 2-4 yrs", "8+ years preferred") == (2, 4)

def test_salary():
    assert parse_salary("CTC: 8 - 12 LPA") == (800000, 1200000)
    assert parse_salary("Salary ₹ 6,00,000 - 9,00,000 per annum") == (600000, 900000)
    assert parse_salary("INR 50,000 - 80,000 per month") == (600000, 960000)
    assert parse_salary("Competitive salary") == (None, None)
    assert parse_salary("10-12 years experience") == (None, None)

def test_locations():
    r = parse_locations(["Bangalore, Karnataka, India"])
    assert r["cities"] == ["Bengaluru"] and r["in_india"] is True
    r = parse_locations(["Gurgaon", "New Delhi"])
    assert r["cities"] == ["Gurugram", "Delhi"] and r["region"] == "Delhi NCR"
    assert parse_locations(["Navi Mumbai"])["cities"] == ["Navi Mumbai"]
    assert parse_locations(["Salem, Oregon, USA"])["in_india"] is None
    assert parse_locations(["Remote, India"])["is_remote"] is True
    assert parse_locations(["San Francisco, CA"])["in_india"] is None

def test_title_and_company_keys():
    assert normalize_title("Sr. SFDC Developer - Urgent Hiring") == normalize_title("Senior Salesforce Developer")
    assert normalize_company("Infosys Limited") == normalize_company("Infosys")
    assert normalize_company("Tata Consultancy Services") == "tcs"
    assert normalize_company("Salesforce, Inc.") == "salesforce"

def test_band():
    assert experience_band(None) == "Not stated"
    assert experience_band(3) == "2-5 yrs"
    assert experience_band(12) == "12+ yrs"

def test_experience_takes_overall_requirement():
    d = "MINIMUM QUALIFICATIONS 2+ years hands-on Salesforce delivery in Health Cloud. 6+ years in consulting."
    assert parse_experience("", d) == (6, None)
    assert parse_experience("", "Overall 8-10 years of experience, with 3+ years in Apex") == (8, 10)

def test_boilerplate_stripped():
    from sfjobs.models import RawPosting
    from sfjobs.pipeline import strip_boilerplate
    blurb = "Agentforce is the future of AI, and you are the future of Salesforce here."
    raws = [RawPosting("s", "company", str(i), f"Job {i}", "X", "u", description=f"Role {i} detail text that is unique enough to keep\n{blurb}") for i in range(10)]
    strip_boilerplate(raws)
    assert all("Agentforce" not in r.description for r in raws)
    assert all("unique enough" in r.description for r in raws)


def test_boilerplate_remembered_across_runs():
    from sfjobs.models import RawPosting
    from sfjobs.pipeline import strip_boilerplate
    blurb = "Agentforce is the future of AI, and you are the future of Salesforce here."
    first = [RawPosting("s", "company", str(i), "J", "X", "u", description=f"Unique role text number {i} here\n{blurb}") for i in range(10)]
    learned = strip_boilerplate(first)
    # next day: 9 known postings come back cleaned, 1 new one still has the blurb
    second = [RawPosting("s", "company", str(i), "J", "X", "u", description=f"Unique role text number {i} here") for i in range(9)]
    second.append(RawPosting("s", "company", "new", "J", "X", "u", description=f"Brand new role description text\n{blurb}"))
    strip_boilerplate(second, learned)
    assert "Agentforce" not in second[-1].description
