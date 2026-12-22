"""Claims in English from quotes in another language: translated names are supported, invented ones are not."""
from investigator import claims
from investigator import foreign_terms as F
from investigator.types import Page


def keep(claim, quote, date=""):
    page = Page(url="https://news.example/a", success=True, title="Notícia", content=f"Texto. {quote} Fim.")
    r = claims.extract_page({"claims": [{"claim": claim, "quote": quote, "subject": "", "date": date, "attribution": "",
                                         "status": "reported", "originator": ""}]}, page.url, page.title, 0, page.content, page)
    return [c.claim for c in r.candidates]


def test_translated_names_are_supported():
    for claim, quote in (
            ("The Public Prosecutor's Office ordered searches in 42 places.", "O Ministério Público ordenou buscas em 42 locais."),
            ("João Silva is the target of an inquiry at the Supreme Court of Justice.", "João Silva é alvo de um inquérito no Supremo Tribunal de Justiça."),
            ("The office admitted a third error in the case.", "O gabinete admitiu um terceiro erro no processo."),
            ("João Silva resigned as Prime Minister on November 7, 2023.", "João Silva demitiu-se de primeiro-ministro a 7 de novembro de 2023.")):
        assert keep(claim, quote) == [claim]


def test_what_the_quote_does_not_say_is_still_dropped():
    quote = "O Ministério Público ordenou buscas em 42 locais."
    for claim in ("The Public Prosecutor's Office ordered searches in 43 places.",          # figure
                  "The Public Prosecutor's Office ordered searches in Lisbon.",            # place
                  "The Supreme Court ordered searches in 42 places.",                      # another body
                  "The office of Prosecutor Maria Costa ordered searches in 42 places."):  # person
        assert keep(claim, quote) == [], claim
    for claim, quote in (
            ("The company paid 11 bribes.", "A empresa pagou vários subornos em novembro."),
            ("The deal closed in March.", "O negócio foi um marco para a empresa."),
            ("A fourth suspect was heard.", "O suspeito foi ouvido na quarta-feira."),
            ("The second search took place.", "A busca teve lugar na segunda-feira."),
            ("The Constitutional Court freed Galamba.", "O tribunal libertou Galamba; o XXIII Governo Constitucional caiu."),
            ("Galamba was the second suspect heard.", "Galamba foi ouvido como suspeito, segundo o Ministério Público."),
            ("The second search took place.", "A busca teve lugar na segunda, 7 de novembro."),
            ("The fourth search took place.", "A busca teve lugar num quarto."),
            ("The Court of Appeal knew the firm.", "A relação de Galamba com a empresa era conhecida."),
            ("He signed the deal in January.", "Ele assinou o contrato no Rio de Janeiro."),
            ("He signed the deal in July.", "El contrato fue firmado por Julio Sánchez."),
            ("The Attorney General accused Galamba.", "A procuradora-geral adjunta acusou Galamba."),
            ("The Office of Costa ordered searches.", "O Ministério Público ordenou buscas e ouviu Costa.")):
        assert keep(claim, quote) == [], claim
    assert keep("He was the first minister heard.", "O primeiro-ministro foi ouvido.") == []   # a title, not a rank


def test_an_english_quote_keeps_the_strict_check():
    assert not F.is_foreign("The mayor of the city said the premier had left.")
    assert F.still_missing(["largest"], "The largest city.", "The mayor of the city spoke.") == ["largest"]


def test_the_verb_may_is_not_a_month():
    assert keep("The losses may have exceeded the limit.", "The losses could have exceeded the limit.")
    assert F.still_missing(["5"], "It closed in May and may reopen.", "It closed and may reopen.") == ["5"]
    for claim in ("It may cost $5 million.", "It may reach $5bn.", "It may reach 5m.", "It may end on the 5th.", "It may take five days."):
        assert F.still_missing(["5"], claim, "It may take a while.") == ["5"], claim


def test_a_formal_suspect_is_not_a_defendant_nor_an_order_an_indictment():
    assert keep("There are nine defendants in the case.", "Há nove arguidos no processo.") == \
        ["There are nine formal suspects (arguidos) in the case."]
    assert keep("The indictment order states that he pressed officials.", "Lê-se no despacho que ele pressionou os membros do Governo.") == \
        ["The order setting out the suspicions states that he pressed officials."]
    charged = "Os dois arguidos conhecem hoje o despacho de acusação."
    assert F.fix_terms("The two defendants receive the indictment today.", charged) == "The two defendants receive the indictment today."
    for quote, claim in (("O juiz assinou o despacho de pronúncia de Lima.", "The judge signed the indictment of Lima."),
                         ("Costa é arguido. Lima é réu.", "Lima is a defendant."),
                         ("O Ministério Público acusou 12 arguidos.", "Prosecutors charged 12 defendants."),
                         ("Os arguidos foram condenados.", "The defendants were convicted."),
                         ("Os arguidos foram absolvidos.", "The defendants were acquitted."),
                         ("Os arguidos vão ser julgados em maio.", "The defendants will be tried in May.")):
        assert F.fix_terms(claim, quote) == claim


def test_institutions_places_and_numbers_of_the_second_portuguese_case():
    from investigator.foreign_terms import still_missing as missing
    for gap, claim, quote in (
            (["Public", "Prosecutor", "Office"], "The Public Prosecutor's Office alleged it.", "Para o MP, o ex-ministro da Economia terá sido corrompido."),
            (["Economy"], "He was Minister of Economy.", "enquanto ministro da Economia do governo"),
            (["State"], "He must pay the State 4.9 million euros.", "condenado a pagar ao Estado uma verba de 4,9 milhões de euros"),
            (["European", "Court", "Human", "Rights"], "A complaint went to the European Court of Human Rights.", "uma queixa no Tribunal Europeu dos Direitos Humanos"),
            (["15000"], "He received 15,000 euros a month.", "foi recebendo 15 mil euros por mês"),
            (["6"], "He was sentenced to six years.", "a condenação do ex-banqueiro a seis anos de prisão"),
            (["2.5"], "It gave 2.5 billion euros.", "traduziu-se em 2500 milhões de euros de receitas para a empresa"),
            (["Monday"], "It was known on a Monday.", "conhecida esta segunda-feira, o documento")):
        assert missing(gap, claim, quote) == [], claim
    for gap, claim, quote in (
            (["15000"], "He received 15,000 euros.", "um prejuízo de 15 mil milhões de euros para os contribuintes"),
            (["16000"], "He received 16,000 euros.", "foi recebendo 15 mil euros por mês"),
            (["7"], "He was sentenced to seven years.", "a condenação do ex-banqueiro a seis anos de prisão"),
            (["State"], "The State paid.", "tem estado a pagar uma verba aos bancos"),
            (["Economy"], "He was Economy Minister.", "o ministro falou da economia do país"),
            (["3"], "The court sentenced them in March 2025.", "o tribunal condenou os três arguidos em 2025"),
            (["2"], "It was decided in February.", "a decisão foi assinada por duas juízas"),
            (["2.5"], "It gave 2.5 million euros.", "traduziu-se em 2500 milhões de euros de receitas para a empresa"),
            (["6"], "It cost 6 million euros.", "foram ouvidos seis arguidos no processo"),
            (["6"], "The fine was €6m.", "foram ouvidos seis arguidos no processo"),
            (["6"], "It cost six million euros.", "foram ouvidos seis arguidos no processo"),
            (["Portuguese", "State"], "The Portuguese State lost 840 million.", "O Estado angolano perdeu 840 milhões"),
            (["Ministry"], "The Ministry accused him.", "O Ministério Público acusou o arguido"),
            (["Public", "Prosecutor", "Office"], "The Public Prosecutor's Office approved the rule.", "A MP 936 foi aprovada pelo Congresso"),
            (["United", "States", "State"], "The State Department said so.", "segundo os Estados Unidos, que não o dizem")):
        assert missing(gap, claim, quote), claim
