"""Kinds of company filings with the SEC: what each form and each item of a Form 8-K reports, in plain words.

A current report (Form 8-K) names the events it is about by number. Forms that are not listed here, such as the
prospectuses of a bank's structured notes, are not stored.
"""

TOPICS: dict[str, str] = {
    "results": "Results",
    "reports": "Annual and quarterly reports",
    "management": "Directors and officers",
    "deals": "Deals and agreements",
    "financing": "Financing",
    "warnings": "Warning signs",
    "owners": "Large owners",
    "votes": "Shareholder votes",
    "other": "Other events",
}

# Item of Form 8-K -> topic, and what it reports.
ITEMS: dict[str, tuple[str, str]] = {
    "1.01": ("deals", "Material agreement signed"),
    "1.02": ("deals", "Material agreement ended"),
    "1.03": ("warnings", "Bankruptcy or receivership"),
    "1.04": ("other", "Mine safety"),
    "1.05": ("warnings", "Material cybersecurity incident"),
    "2.01": ("deals", "Purchase or sale of assets completed"),
    "2.02": ("results", "Results of operations"),
    "2.03": ("financing", "New debt or other obligation"),
    "2.04": ("warnings", "Event that makes debt due earlier"),
    "2.05": ("warnings", "Costs of a restructuring"),
    "2.06": ("warnings", "Material impairment"),
    "3.01": ("warnings", "Delisting notice or move of the listing"),
    "3.02": ("financing", "Shares sold without registration"),
    "3.03": ("financing", "Change to the rights of security holders"),
    "4.01": ("warnings", "Change of auditor"),
    "4.02": ("warnings", "Earlier financial statements no longer reliable"),
    "5.01": ("deals", "Change of control"),
    "5.02": ("management", "Directors or officers: change, election or pay"),
    "5.03": ("other", "Change to articles, bylaws or fiscal year"),
    "5.04": ("other", "Trading paused in an employee plan"),
    "5.05": ("other", "Change to the code of ethics"),
    "5.06": ("other", "Change of shell company status"),
    "5.07": ("votes", "Result of a shareholder vote"),
    "5.08": ("votes", "Directors nominated by shareholders"),
    "7.01": ("other", "Disclosure to investors"),
    "8.01": ("other", "Other event"),
}
EXHIBITS = "9.01"  # names the attachments, not an event

CURRENT = ("8-K", "8-K12B", "8-K12G3", "8-K15D5")
STAKES = ("SCHEDULE 13D", "SCHEDULE 13G", "SC 13D", "SC 13G")

# Form -> topic, and what it is. An amendment ("10-K/A") is the same kind of filing.
FORMS: dict[str, tuple[str, str]] = {
    "10-K": ("reports", "Annual report"),
    "10-KT": ("reports", "Annual report of a changed fiscal year"),
    "10-Q": ("reports", "Quarterly report"),
    "20-F": ("reports", "Annual report"),
    "40-F": ("reports", "Annual report"),
    "6-K": ("reports", "Report of a foreign company"),
    "NT 10-K": ("warnings", "Annual report is late"),
    "NT 10-Q": ("warnings", "Quarterly report is late"),
    "NT 20-F": ("warnings", "Annual report is late"),
    "S-4": ("deals", "Registration of shares for a merger"),
    "F-4": ("deals", "Registration of shares for a merger"),
    "425": ("deals", "Communication about a merger"),
    "SC TO-T": ("deals", "Tender offer by another party"),
    "SC TO-I": ("deals", "Tender offer for own shares"),
    "SC 14D9": ("deals", "Answer to a tender offer"),
    "PREM14A": ("deals", "Preliminary proxy statement about a merger"),
    "DEFM14A": ("deals", "Proxy statement about a merger"),
    "S-1": ("financing", "Registration of an offering"),
    "F-1": ("financing", "Registration of an offering"),
    "S-3": ("financing", "Registration of future offerings"),
    "S-3ASR": ("financing", "Registration of future offerings"),
    "F-3": ("financing", "Registration of future offerings"),
    "F-3ASR": ("financing", "Registration of future offerings"),
    "424B1": ("financing", "Prospectus"),
    "424B4": ("financing", "Prospectus"),
    "424B5": ("financing", "Prospectus supplement"),
    "PRE 14A": ("votes", "Preliminary proxy statement"),
    "DEF 14A": ("votes", "Proxy statement"),
    "DEFA14A": ("votes", "Additional proxy material"),
    "DEFC14A": ("votes", "Proxy statement in a contest"),
    "PX14A6G": ("votes", "Letter of a shareholder about a vote"),
    **{form: ("owners", "Stake above 5%") for form in STAKES},
}


def base(form: str) -> str:
    return form.removesuffix("/A")


def is_kept(form: str) -> bool:
    return base(form) in FORMS or base(form) in CURRENT
