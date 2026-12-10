from sfjobs.classify import classify

def yes(title, desc=""):
    c = classify(title, desc); assert c.is_salesforce, (title, c.match_reason); return c

def no(title, desc=""):
    c = classify(title, desc); assert not c.is_salesforce, (title, c.match_reason); return c

def test_title_matches():
    assert yes("Salesforce Developer").role == "Developer / Engineer"
    assert yes("Senior SFDC Administrator").role == "Administrator"
    assert yes("Salesforce Technical Architect").role == "Architect"
    assert yes("SFMC Specialist").products == ["Marketing Cloud"]
    assert yes("Vlocity Developer").role == "Developer / Engineer"

def test_description_tech_skills():
    yes("Software Engineer", "Build Lightning Web Components and Apex triggers on Salesforce.")
    yes("CRM Developer", "Hands-on Salesforce development, SOQL, Visualforce.")

def test_crm_mention_only_rejected():
    assert no("Inside Sales Executive", "Experience with Salesforce CRM is a plus.").match_reason == "crm-mention-only"
    no("Account Executive", "You will manage your pipeline in Salesforce.")
    no("Recruiter", "Salesforce recruiting experience")   # recruiter hiring SF people is not a SF job

def test_sales_team_phrase():
    no("Regional Manager - Pharma", "Lead our field sales force of 40 reps")

def test_other_vendor_products():
    no("Oracle CPQ Consultant", "Oracle CPQ Cloud implementation")
    no("SAP Commerce Cloud Developer", "SAP Hybris / SAP Commerce Cloud")
    no("Adobe Marketing Cloud Specialist", "Adobe Marketing Cloud campaigns")
    yes("CPQ Consultant", "Salesforce CPQ and Revenue Cloud implementation")

def test_mulesoft_tagged():
    c = yes("MuleSoft Developer", "Anypoint platform, DataWeave")
    assert c.is_mulesoft
    c = yes("Salesforce Integration Developer", "Apex, MuleSoft, REST")
    assert not c.is_mulesoft and "MuleSoft" in c.products

def test_tableau_slack_excluded():
    no("Tableau Developer", "Build dashboards in Tableau")
    no("Slack Admin", "Administer Slack workspace")

def test_unrelated():
    assert no("Java Developer", "Spring Boot").match_reason == "no-salesforce-signal"

def test_required_skill_line():
    c = yes("Custom Software Engineer", "Must have skills : Salesforce Technical Architecture\nGood to have skills : NA")
    assert c.match_reason == "required-skill"
    c = yes("Custom Software Engineer", "Must have skills : Salesforce Data 360")
    assert "Data Cloud" in c.products
    no("Account Manager", "Must have skills: Salesforce CRM usage")   # business role

def test_mulesoft_in_description():
    c = yes("Specialist - Software Engineering", "Job Title MuleSoft Developer. Anypoint, DataWeave")
    assert c.is_mulesoft
    no("Java Developer", "Our company also uses MuleSoft somewhere")

def test_rlm_and_veeva():
    assert "CPQ / Revenue Cloud" in yes("Digital CRM Architect", "Salesforce Revenue Lifecycle Management, Apex").products
    assert "Veeva CRM" in yes("Veeva CRM Developer").products

def test_salesforce_role_noun_in_description():
    yes("Senior Consultant | Automation Testing", "We are hiring a Salesforce Functional Tester for our practice.")
    yes("Manager | Automation Testing", "Role: Salesforce Automation Lead / Manager")

def test_minor_mention_in_platform_list():
    c = no("Business Consulting PI - GOV", "Skills: SAP S/4HANA, Oracle EBS, Workday, ServiceNow, Salesforce Administration (3+ years)")
    assert c.match_reason == "minor-mention"
    no("Technical Solution Architect - ThingWorx", "ThingWorx, Unity/Salesforce integration design, Azure IoT, SAP")
    # several Salesforce mentions alongside other platforms still counts
    yes("Integration Engineer", "Salesforce Apex triggers, LWC, SOQL; integrations with SAP and Oracle")

def test_business_role_in_salesforce_practice():
    assert no("Senior Marketing Specialist (CRM/Salesforce Practice)", "Run campaigns, events and content").match_reason == "business-role-in-sf-practice"
    yes("Salesforce Practice Lead", "Lead Apex and LWC delivery")   # not a business title
