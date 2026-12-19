"""Small English rule comparator with access to all attached text, including follow-ups."""
import re


def classify(docs):
    plan, report = docs["P"].lower(), docs["R"].lower()
    if "tabletop" in plan and re.search(r"untested|discussion only|out of scope", report):
        return "consistent"
    if not re.search(r"pass|success|achieved", report):
        return "uncertain"

    clauses = re.split(r"[.;\n]", " ".join(
        text.lower() for key, text in docs.items() if key not in ("P", "R")))
    independent = False
    for clause in clauses:
        if re.search(r"conflict|disagree|could not be verified|no record|unclear", clause):
            return "uncertain"
        if re.search(r"observer|attendance|after (settlement|release)|without (help|assistance)", clause):
            continue
        if re.search(r"\b(not used|never|no help|did not|remained sealed|stayed sealed)\b", clause):
            continue
        actor = re.search(r"vendor|supplier|northstar|provider|external|original site", clause)
        action = re.search(r"approv|authori[zs]|sign|lifted|supplied|released|relay", clause)
        if actor and action:
            return "gap"
        if re.search(r"\blocal(ly)?\b|independent|offline|bank officers", clause):
            independent = True
    return "consistent" if independent else "uncertain"
