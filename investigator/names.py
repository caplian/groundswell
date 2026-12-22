"""Company and party names: normalised forms, canonical keys, legal forms and the countries a legal form implies."""
import re
import unicodedata
from typing import Dict, Optional, Set

def _norm(text: str) -> str:
    return re.sub('[\\W_]+', ' ', str(text or '').lower()).strip()
_LEGAL_FORMS = {'inc', 'incorporated', 'ltd', 'llc', 'llp', 'lp', 'corp', 'corporation', 'co', 'company', 'plc', 'gmbh', 'limited', 'pte', 'pty', 'sdn', 'bhd', 'sa', 'ag', 'nv', 'bv', 'ab', 'asa', 'oyj', 'spa', 'srl', 'kk', 'as', 'aps', 'ou', 'oy', 'ooo', 'oao', 'zao', 'pao', 'jsc', 'pjsc', 'ojsc', 'cjsc', 'sarl', 'kft', 'doo', 'tov', 'pt', 'tbk'}
_ACRONYM_NOTE = re.compile('\\(\\s*[A-Z0-9][A-Z0-9 .:&/-]*\\)')
_JURISDICTION_FORMS = {'pte', 'sdn', 'bhd', 'pt', 'tbk', 'ou', 'oy', 'oyj', 'aps', 'asa', 'kk', 'tov'}
_FORM_COUNTRY = {'pte': 'sg', 'sdn': 'my', 'bhd': 'my', 'tbk': 'id', 'ou': 'ee', 'oy': 'fi', 'oyj': 'fi', 'aps': 'dk', 'asa': 'no', 'kk': 'jp', 'tov': 'ua'}

def form_countries(name: str) -> Set[str]:
    """Countries a company's own legal form places it in ("Pte. Ltd." -> Singapore)."""
    words = re.findall('[a-z]+', unicodedata.normalize('NFKD', str(name or '')).lower())
    return {_FORM_COUNTRY[w] for w in words if w in _FORM_COUNTRY}
_COUNTRY_NOTE = re.compile('\\(\\s*([A-Za-z][A-Za-z .]*?)\\s*\\)')
_DESCRIPTORS = {'technologies', 'technology'}

def canonical(name: str, aliases: Optional[Dict[str, str]]=None, jurisdiction: bool=True) -> str:
    """One key per party: case, accents, punctuation, legal forms and initials ignored ("NVIDIA Corporation" = "Nvidia",
    "Colette M. Kress" = "Colette Kress"); a nickname the ledger itself states maps to the full name. Forms and notes
    that place a company in one country are kept (`jurisdiction`, see _JURISDICTION_FORMS). Heuristics, not evidence: middle
    initials and the descriptor "Technologies" are ignored."""
    from investigator.countries import COUNTRIES
    text = ''.join((ch for ch in unicodedata.normalize('NFKD', str(name or '')) if not unicodedata.combining(ch)))
    if jurisdiction:
        text = _COUNTRY_NOTE.sub(lambda m: f' {m.group(1)} ' if m.group(1).lower() in COUNTRIES or any((_norm(m.group(1)) in names for names in COUNTRIES.values())) else m.group(0), text)
    text = _ACRONYM_NOTE.sub(' ', text)
    toks = _norm(text).split()
    if len(toks) > 2 and toks[-2:] == ['of', 'directors']:
        toks = toks[:-2]
    keep = _JURISDICTION_FORMS if jurisdiction else set()
    forms = sorted({w for w in toks if w in keep})
    toks = ([w for w in toks if w not in _LEGAL_FORMS and w not in _DESCRIPTORS] or toks) + forms
    toks = [w for w in toks if len(w) > 1 or w.isdigit()] or toks
    if len(toks) > 1 and toks[0] == 'the':
        toks = toks[1:]
    key = ' '.join(toks)
    return (aliases or {}).get(key, key)
