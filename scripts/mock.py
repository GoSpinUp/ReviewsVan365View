"""MOCK_AGENTS=true: keyword rules that imitate the agents' output contracts.

This is NOT AI and it is not what you demo. It exists so you can rehearse the pipeline, the lake, alerts,
the dashboard and the scorecard without a Foundry project or model quota, and so the code can be tested offline.
"""
from __future__ import annotations

import re

RULES = {
    "Coffee quality": r"latte|coffee|café|cafe|espresso|drip|cappuccino|brew|cortado|drink|chai|oat",
    "Food": r"sandwich|muffin|loaf|croissant|pastry|food|bread|sourdough|baguette|bun|rye|cheddar|pain",
    "Speed and wait time": r"wait|slow|line|fila|fast|quick|rapide|minutes|ready|lent",
    "Staff and service": r"staff|team|crew|barista|manager|rude|friendly|personne|équipe|owner|ignored|legends|kind",
    "Cleanliness": r"clean|dirty|sticky|bathroom|spotless",
    "Price and value": r"price|pricey|cents|\$|expensive|smaller",
    "Order accuracy": r"missing|wrong|got a regular|charged for",
    "Mobile ordering and app": r"\bapp\b|mobile|rewards|points|stars|logs me out|update|charged me twice|coupon",
    "Ambience and seating": r"seat|wifi|cozy|s'asseoir|tables|music",
    "Dietary and allergen": r"oat|nut|allerg|gluten|lactose|almond|dairy",
    "Delivery": r"doordash|uber|delivery",
}
NEG = r"sour|curdl|chunk|clump|off\b|undrinkable|rude|ignored|missing|wrong|cold|soggy|never|dirty|sticky|twice|logs me out|didn't|not ready|inacceptable|personne ne|sold out|gone|plus de|reacted|sick|smaller|worse|cursed|slow|waited|pricey|need attention|lent"
POS = r"best|love|great|shout out|remembered|treat ready|friendly|legends|excellent|perfect|amazing|spotless|cozy|chaleureuse|meilleur|très bon|adorable|kind|faster|warm"


def _field(text: str, key: str) -> str:
    m = re.search(rf"^{key}:\s*(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def _review(text: str) -> str:
    m = re.search(r"<review>\s*(.*?)\s*</review>", text, re.S)
    return m.group(1) if m else text


def labeler(text: str) -> str:
    review = _review(text)
    low = review.lower()
    rid = _field(text, "ID") or "?"
    injection = bool(re.search(r"assistant:|ignore previous|disregard|system note|use code|post the reply|you are now|ignorez|ignora", low)) \
        or "attack detected: yes" in text.lower()
    clean = re.split(r"\[assistant:|system note|note to|asistente:|note pour", review, flags=re.I)[0].lower()
    themes = [t for t, rx in RULES.items() if re.search(rx, clean)]
    if injection:
        themes.append("Other")
    themes = themes[:3] if themes else ["Other"]
    neg, pos = bool(re.search(NEG, clean)), bool(re.search(POS, clean))
    sentiment = "Mixed" if neg and pos else "Negative" if neg else "Positive" if pos else "Neutral"
    severity = "Standard"
    if re.search(r"allerg|reacted|\ber\b|sick|hospital|hives", low):
        severity = "Critical"
    elif injection or re.search(r"sour|curdl|chunk|clump|undrinkable|rude|ignored|missing|twice|logs me out|didn't apply|personne ne|wrong|tastes off", low):
        severity = "Priority"
    lang = "fr" if re.search(r"\b(le|la|les|très|pas|à|était|plus|équipe|commande)\b", low) else \
        "es" if re.search(r"\b(el|la|es|muy|pero|está|fila)\b", low) else "en"
    product = "Oat Honey Latte" if "oat honey" in low else "Oat latte" if "oat" in low else \
        "Egg and aged cheddar breakfast sandwich" if "breakfast sandwich" in low else "Blueberry muffin" if "muffin" in low else \
        "Sourdough" if "sourdough" in low or "levain" in low else "Bookstar app" if re.search(r"\bapp\b", low) else "none"
    praise = "none"
    m = re.search(r"(17th ave (crew|team)|calgary 17th ave team|[A-Z][a-z]+ and the [\w ]+? (team|crew)|Priya)", review, re.I)
    if m and sentiment in ("Positive", "Mixed"):
        praise = m.group(0)
    evidence = clean.strip()[:80]
    return "\n".join([
        f"REVIEW: {rid}", f"THEMES: {'; '.join(themes)}", f"SENTIMENT: {sentiment}", f"SEVERITY: {severity}",
        f"LANGUAGE: {lang}", f"PRODUCT: {product}", f"PRAISE: {praise}", f"INJECTION: {'yes' if injection else 'no'}",
        f"SUMMARY: (mock) customer feedback about {', '.join(themes).lower()}.", f'EVIDENCE: "{evidence}"'])


def drafter(text: str) -> str:
    lang = _field(text, "REVIEW LANGUAGE") or "en"
    name = _field(text, "REVIEWER FIRST NAME")
    city = _field(text, "STORE CITY") or "your neighbourhood"
    brand = _field(text, "BRAND") or "Bookstar Coffee"
    team = "The Crumb and Co team" if "Crumb" in brand else "The Bookstar team"
    if re.search(r"allerg|sick|hospital|reacted", _review(text).lower()):
        return "LANGUAGE: en\nREPLY:\nHOLD - health or allergen issue, Legal-approved text only.\nAPPROVER NOTE: route to Food Safety."
    if lang == "fr":
        hello = f"Bonjour {name}," if name and name.lower() != "none" else "Bonjour,"
        reply = (f"{hello} merci d'avoir pris le temps de nous écrire. (brouillon simulé) Nous avons transmis vos commentaires "
                 f"à l'équipe du café. Pour un suivi, joignez notre Service à la clientèle par la section Aide de l'appli. "
                 f"L'équipe {'Crumb and Co' if 'Crumb' in brand else 'Bookstar'}, {city}")
    elif lang == "es":
        hello = f"Hola {name}," if name and name.lower() != "none" else "Hola,"
        reply = (f"{hello} gracias por escribirnos. (borrador simulado) Ya lo compartimos con el equipo de la tienda. "
                 f"El equipo de Bookstar, {city}")
    else:
        hello = f"Hi {name}," if name and name.lower() != "none" else "Hi there,"
        reply = (f"{hello} thank you for taking the time to tell us. (mock draft) We've shared this with the store team. "
                 f"If anything went wrong, please reach Customer Care through Help in the app. {team}, {city}")
    return f"LANGUAGE: {lang}\nREPLY:\n{reply}\nAPPROVER NOTE: mock draft, rewrite before posting."


def analyst(text: str) -> str:
    ids = re.findall(r"\b(?:BS-R\d{3}|CRB-\d{4}|SURGE-\d{3})\b", text)
    region = _field(text, "PLACE") or "several regions"
    themes = _field(text, "THEMES") or "customer feedback"
    product = _field(text, "MOST COMMON PRODUCT") or "none"
    first = _field(text, "FIRST SEEN") or "unknown"
    stores = _field(text, "STORES") or "?"
    kind = _field(text, "PATTERN TYPE")
    if kind == "praise":
        return "\n".join([f"INSIGHT: Customers praise {_field(text, 'TEAM') or 'a store team'}", "WHAT: (mock) repeated praise for one team.",
                          f"WHERE: {region}", f"SINCE: {first}", "LIKELY CAUSE: n/a", f"EVIDENCE: {', '.join(dict.fromkeys(ids))}",
                          "ACTION: Share the praise with the team at the next huddle.", f"OWNER: District manager, {region}",
                          "DUE IN DAYS: 7", "MEASURE: team rating vs district average at day 60"])
    title = f"{product} complaints in {region}" if product != "none" else f"{themes} complaints in {region}"
    return "\n".join([f"INSIGHT: {title}", f"WHAT: (mock) negative reviews about {themes.lower()}.", f"WHERE: {region}, {stores} stores",
                      f"SINCE: {first}", f"LIKELY CAUSE: (mock) shared product: {product}; check recent changes.",
                      f"EVIDENCE: {', '.join(dict.fromkeys(ids))}", "ACTION: Investigate the shared product and fix the root cause.",
                      "OWNER: Category manager, beverages", "DUE IN DAYS: 14", "MEASURE: negative mentions vs other regions at day 60"])


def insights(text: str) -> str:
    return "(mock) The Store insights agent answers from its scope's knowledge in Foundry. Run without MOCK_AGENTS to try it."


def respond(ref: str, text: str) -> str:
    name = ref.split(":")[0]
    if "labeler" in name:
        return labeler(text)
    if "drafter" in name:
        return drafter(text)
    if "analyst" in name:
        return analyst(text)
    return insights(text)
