"""Claims written in English from a quote in another language.

The support check (claim_rules.claim_gap) wants every name a claim states to be in its quote, so "Public Prosecutor's
Office" failed against "Ministério Público" and the claim was dropped: 36 right claims of 65 drops on two runs of a
Portuguese case. `still_missing` takes off the missing words that belong to a whole English expression for a term
the quote or title really has; a name, number or rank with no such term stays missing and the claim is still dropped. `fix_terms` corrects two
translations that turn a suspicion into an accusation (Portuguese criminal procedure): an "arguido" is a formal
suspect, not a defendant, and a "despacho (de indiciação)" is not an indictment.

Both act only on a quote that is not in English (`is_foreign`): some terms are English words with another meaning
("mayor", "premier"). The table is hand-written from the terms' ordinary translations."""
from __future__ import annotations

import re
from typing import List

from investigator.claim_rules import _fold

_EN = set("the of and to in is was were that for on with as by at from has have had be been are it its an which this".split())
_OTHER = set("o os as da do das dos em no na nos nas um uma que para por com ao aos foi sao pelo pela mais el la los las del en "
             "una y con se su al le les des du et est dans pour par sur une au aux der die das und ist von den dem mit im zu "
             "auf il di che della nel gli per sono e".split())


def is_foreign(text: str) -> bool:
    """More function words of another language than of English; with none of either, letters English does not use."""
    words = re.findall(r"[a-z]+", _fold(text).lower())
    en, other = sum(w in _EN for w in words), sum(w in _OTHER for w in words)
    return other > en or (en == other == 0 and _fold(text) != str(text))


_PROSECUTION = r"Public Prosecutor(?:'s Office|s' Office|s)?|Public Prosecution Service|Prosecutor's Office|Public Ministry"
# term in the quote or title (accents off, any case) -> the English expressions it supports, matched whole in the claim
_TERMS = [(re.compile(rf"\b(?:{t})\b", re.I), re.compile(rf"\b(?:{e})\b")) for t, e in (
    # prosecutors and courts
    (r"ministerio publico|(?:o|do|ao|no|pelo) (?-i:MP)|procuradores|ministere public|pubblico ministero|staatsanwaltschaft|fiscalia", _PROSECUTION),
    (r"dciap|departamento central de investigacao e acc?ao penal",
     r"Central Department (?:of|for) (?:Criminal )?Investigation and (?:Criminal |Penal )?(?:Action|Prosecution)|"
     r"Central (?:Criminal )?Investigation and (?:Criminal |Penal )?(?:Action|Prosecution) Department"),
    (r"(?:juizo|tribunal) central criminal", r"Central Criminal Court"), (r"juiz(?:a|es|as)?", r"Judges?"),
    (r"juiz de instrucao(?: criminal)?", r"(?:Criminal )?Investigati(?:on|ng) Judge|(?:Criminal )?Instruction Judge"),
    (r"tribunal europeu dos direitos (?:humanos|do homem)|tribunal europeo de derechos humanos", r"European Court of Human Rights"),
    (r"conselho superior da magistratura", r"(?:Superior|High) Council of the (?:Judiciary|Magistracy)"),
    (r"procurador(?:a)?[- ]geral(?![- ]adjunt)|procuradoria[- ]geral|fiscal general|procureur general",
     r"(?:Attorney|Prosecutor)[- ]General(?:'s Office)?|Public Prosecutor(?:'s Office)?"),
    (r"supremo tribunal de justica|stj", r"Supreme Court(?: of Justice)?"), (r"tribunal supremo|corte suprema|cour supreme", r"Supreme Court"),
    (r"tribunal constitucional", r"Constitutional Court"),
    (r"tribunal da relacao|relacao d[eo] (?:lisboa|porto|coimbra|evora|guimaraes)|cour d'appel|corte d'appello", r"Courts? of Appeals?|Appeals? Court|Appellate Court"),
    # government
    (r"primeir[oa][- ]ministr[oa]|primer ministro|premier ministre|primo ministro", r"Prime Minister"),
    (r"ministr[oa] d[ao]s? infraestruturas", r"Infrastructures? Minister|Minister (?:of|for) (?:the )?Infrastructures?"),
    (r"ministr[oa] (?:socialista )?(?:da|de) economia", r"Economy Minister|Minister (?:of|for) (?:the )?Economy"),
    (r"ministerio(?! publico)", r"Ministry"), (r"(?-i:Estado)(?! novo)", r"State"), (r"estado portugues", r"Portuguese State"),
    (r"autoridade da concorrencia", r"Competition Authority"), (r"autoridade tributaria", r"Tax Authority"),
    (r"diretor[- ]geral de energia e geologia", r"Director[- ]General (?:of|for) Energy and Geology"),
    # companies, bodies and contracts
    (r"presidente[- ]executivo|presidente ejecutivo", r"CEO|Chief Executive(?: Officer)?|Executive President"),
    (r"conselho de administracao executivo", r"Executive Board(?: of Directors)?"),
    (r"universidade|universidad|universite|universita", r"University"),
    (r"contratos de aquisicao de energia", r"(?:Energy|Power) (?:Purchase|Acquisition) (?:Contracts|Agreements)"),
    (r"custos (?:de|para) (?:a )?manutencao do equilibrio contratual",
     r"Contractual (?:Balance|Equilibrium) Maintenance Costs|Costs (?:of|for) (?:the )?(?:Maintenance of|Maintaining) (?:the )?Contractual (?:Balance|Equilibrium)"),
    (r"ministr[oae]s?", r"Ministers?"), (r"governo constitucional", r"Constitutional Government"), (r"governo|gobierno|gouvernement", r"Government"),
    (r"agencia portuguesa do ambiente", r"Portuguese Environment(?:al)? Agency|APA"),
    (r"assembleia da republica", r"Assembly of the Republic|Parliament"), (r"parlamento|parlement", r"Parliament"),
    (r"presidente da republica", r"President of the Republic"), (r"partido socialista|sede socialista", r"Socialist Party"),
    (r"servico nacional de saude|sns", r"National Health Service"), (r"uniao europeia|union europea|union europeenne", r"European Union"),
    # places
    (r"portugal|portugues(?:a|es|as)?", r"Portugal|Portuguese"), (r"lisboa", r"Lisbon"), (r"suica|suisse|schweiz|suiza|svizzera", r"Switzerland|Swiss"),
    (r"nova iorque|nueva york", r"New York"), (r"ilhas virgens britanicas", r"British Virgin Islands(?:-based)?"),
    (r"panama|panamian[oa]", r"Panama-based|Panamanian|Panama"),
    (r"onu", r"UN|United Nations"), (r"eua|estados unidos|etats[- ]unis|estadounidenses?", r"US|U\.S|USA|United States"),
    # rank: only between an article and a noun. "segundo" alone is "according to", "na segunda" is Monday, and
    # "quarto" is also a room, so there is no fourth
    (r"primeir[oa]s?(?!\s*-?\s*ministr)|primer[oa]?(?!\s+ministr)", r"first"),
    (r"(?:o|um|do|el|un|del) segundo [a-z]{4,}|(?:a|uma|da|la|una) segunda [a-z]{4,}|deuxieme", r"second"),
    *((rf"{d}[- ]feira", en) for d, en in (("segunda", "Monday"), ("terca", "Tuesday"), ("quarta", "Wednesday"), ("quinta", "Thursday"), ("sexta", "Friday"))),
    (r"terceir[oa]|tercer[oa]?|troisieme", r"third"), (r"unic[oa]s?", r"only|sole"))]
# month names as written (março is not marco, a milestone); the support check turns a month of the claim into its number
_MONTHS = {n: (en, re.compile(rf"(?<!Rio de )\b(?:{other})\b(?! (?-i:[A-ZÀ-Ý]))", re.I)) for n, en, other in (
    ("1", "January", "janeiro|enero|janvier"), ("2", "February", "fevereiro|febrero|février"), ("3", "March", "março"),
    ("4", "April", "abril|avril"), ("5", "May", "maio|mayo"), ("6", "June", "junho|junio|juin"), ("7", "July", "julho|julio|juillet"),
    ("8", "August", "agosto|août"), ("9", "September", "setembro|septiembre|septembre"), ("10", "October", "outubro|octubre|octobre"),
    ("11", "November", "novembro|noviembre|novembre"), ("12", "December", "dezembro|diciembre|décembre"))}


_WORDS = {"2": "dois|duas", "3": "tres", "4": "quatro", "5": "cinco", "6": "seis", "7": "sete", "8": "oito", "9": "nove", "10": "dez",
          "11": "onze", "12": "doze"}


_EN_WORDS = {"1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
             "10": "ten", "11": "eleven", "12": "twelve"}


def _month_only(number: str, claim: str) -> bool:
    """The claim names this number's month: the missing number may be the month, which a number word cannot support."""
    return number in _MONTHS and re.search(rf"\b{_MONTHS[number][0]}\b", claim) is not None


def _number_in(number: str, claim: str, quote: str) -> bool:
    """The quote writes this number its own way: "seis anos" for 6 years, "15 mil" for 15,000, "2500 milhões" for 2.5
    billion. "1,2 mil milhões" is 1.2 billion, not 1,200."""
    q, said_in_claim = _fold(quote), rf"(?:\b{_EN_WORDS.get(number, number)}|(?<![\d.,]){re.escape(number)})[\s-]"
    if number in _WORDS and not re.search(said_in_claim + r"*(?:hundred|thousand|[mb]illion|%|per ?cent|(?:k|m|bn)\b)", claim, re.I) and re.search(rf"\b(?:{_WORDS[number]})\b(?! mil)", q, re.I):
        return True
    said = lambda unit: {round(float(n.replace(".", "").replace(",", ".")), 4) for n in re.findall(rf"(?<![\d.,])(\d+(?:[.,]\d+)*) {unit}", q, re.I)}
    try:
        n = float(number)
    except ValueError:
        return False
    return n / 1000 in said(r"mil\b(?! milhoes| millones)") or (n < 1000 and re.search(said_in_claim + "*billion", claim, re.I) is not None and n * 1000 in said(r"(?:milhoes|millones)\b"))


def _states(number: str, claim: str) -> bool:
    """The claim writes this number itself ("11", "$5bn", "5th", "five"), so it is not only there as a month."""
    return bool(re.search(rf"(?<!\d)(?<!\d[.,])0*{number}(?:\.0+)?(?!\d)(?![.,]\d)", claim)
                or re.search(rf"\b{_EN_WORDS.get(number, number)}\b", claim, re.I))


_QWORD = re.compile(r"[a-z]+")
_NUM_WORDS = {"um": 1, "uma": 1, "un": 1, "una": 1, "dois": 2, "duas": 2, "dos": 2, "tres": 3, "quatro": 4, "cuatro": 4,
              "cinco": 5, "seis": 6, "sete": 7, "siete": 7, "oito": 8, "ocho": 8, "nove": 9, "nueve": 9, "dez": 10,
              "diez": 10, "cem": 100, "cien": 100}
_SCALE = {"mil": 1e3, "milhao": 1e6, "milhoes": 1e6, "millon": 1e6, "millones": 1e6, "milliard": 1e9, "milliards": 1e9}


def _cognate(word: str, quote: str) -> bool:
    """C5: the claim's word is the same word as one of the non-English quote's, spelled its own way ("Commission",
    "Comissão"; "Geology", "Geologia"), for a capitalised word only: accents off, the same first two letters, at least 5 letters, and a close
    spelling (difflib ratio >= 0.75). Names and bodies translated word for word pass; a word with no counterpart in
    the quote does not."""
    import difflib
    w = _fold(word).lower()
    if len(w) < 5 or not w.isalpha() or not word[:1].isupper():     # names and bodies only: common words have
        return False                                                  # false friends (pretend/pretende, sensible/sensível)
    for q in set(_QWORD.findall(_fold(quote).lower())):
        if len(q) >= 4 and q[:2] == w[:2] and difflib.SequenceMatcher(None, w, q).ratio() >= 0.75:
            return True
    return False


def _quote_numbers(quote: str) -> set:
    """C5: the numbers a non-English quote writes: "14 963,94" and "14.963,94" as 14963.94, "1,6 mil milhões" as
    1.6e9, "sete mil" as 7000, "quatro milhões" as 4e6 (and the leading number alone: 4)."""
    q = _fold(quote).lower()
    out = set()
    for m in re.finditer(r"(?<![\d.,])(\d{1,3}(?:[ .]\d{3})+|\d+)(?:,(\d+))?(?:\s+(mil(?:\s+milhoes)?|milhoes|millones|milhao|millon))?", q):
        n = float(re.sub(r"[ .]", "", m.group(1)) + ("." + m.group(2) if m.group(2) else ""))
        out.add(round(n, 4))
        if m.group(3):
            scale = 1e9 if m.group(3).startswith("mil ") else _SCALE.get(m.group(3), 1)
            out.add(round(n * scale, 4))
    for m in re.finditer(r"\b(" + "|".join(_NUM_WORDS) + r")\s+(mil|milhoes|millones|milhao|millon)\b", q):
        out |= {float(_NUM_WORDS[m.group(1)]), _NUM_WORDS[m.group(1)] * _SCALE[m.group(2)]}
    return out


def still_missing(gap: List[str], claim: str, quote: str, title: str = "", cognates: bool = False) -> List[str]:
    """`gap` without the words that, everywhere the claim uses them, stand in a translation of a term of the quote (or
    title); without a month or number the quote writes in its own language; and without the "5" the check reads in the English
    verb "may"."""
    if "5" in gap and re.search(r"\bmay\b", claim) and not re.search(r"\bMay\b", claim) and not _states("5", claim):
        gap = [g for g in gap if g != "5"]
    if not gap or not is_foreign(quote):
        return gap
    claim = claim.replace("\u2019", "'")
    evidence = _fold(f"{quote} {title}")
    spans = [m.span() for term, english in _TERMS if term.search(evidence) for m in english.finditer(claim)]

    def covered(word: str) -> bool:
        if word in _MONTHS:
            en, other = _MONTHS[word]
            if re.search(rf"\b{en}\b", claim) and other.search(quote) and not _states(word, claim):
                return True
        if word[:1].isdigit():               # a month of the claim is a number here only when the claim also writes it
            return (word not in _MONTHS or _states(word, claim)) and not _month_only(word, claim) and _number_in(word, claim, quote)
        uses = [m.span() for m in re.finditer(rf"(?<!\w){re.escape(word.replace(chr(0x2019), chr(39)))}(?!\w)", claim)]
        return bool(uses) and all(any(a <= x and y <= b for a, b in spans) for x, y in uses)

    def covered_c5(word: str) -> bool:
        if word[:1].isdigit():
            try:
                return round(float(word), 4) in _quote_numbers(quote)
            except ValueError:
                return False
        parts = [w for w in re.split(r"[-\u2010\u2011]", word) if w]
        return all(_cognate(w, f"{quote} {title}") or len(w) < 3 for w in parts) and any(len(w) >= 5 for w in parts)
    return [g for g in gap if not covered(g) and not (cognates and covered_c5(g))]


_ARGUIDO = re.compile(r"\barguid[oa]s?\b", re.I)
_INDICIACAO = re.compile(r"\bindiciacao\b|\bdespacho\b", re.I)
_CHARGED = re.compile(r"\b(?:acus|pronunci|arquiv|conden|absolv|julg|sentenc)|\breus?\b", re.I)


def fix_terms(claim: str, quote: str) -> str:
    """The claim with "defendant"/"indictment" put right when the quote says arguido / despacho de indiciação, and
    never when the quote also speaks of a formal charge, a trial, a verdict or a closure."""
    q = _fold(quote)
    if not is_foreign(quote) or _CHARGED.search(q):
        return claim
    if _ARGUIDO.search(q) and not re.search(r"arguido|formal suspect", claim, re.I):
        claim = re.sub(r"\bdefendants\b", "formal suspects (arguidos)", claim)
        claim = re.sub(r"\bdefendant\b", "formal suspect (arguido)", claim)
    if _INDICIACAO.search(q):
        claim = re.sub(r"\bindictment(?: (?:order|document))?\b", "order setting out the suspicions", claim)
    return claim
