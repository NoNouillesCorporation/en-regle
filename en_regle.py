#!/usr/bin/env python3
"""En règle : cherche les mentions et fonctions obligatoires d'une boutique en ligne française.

    python3 en_regle.py https://ma-boutique.fr
    python3 en_regle.py ./mon-site            un dossier de fichiers HTML, avant la mise en ligne
    python3 en_regle.py https://ma-boutique.fr --json

L'outil repère des mots et des numéros dans les pages. Il ne remplace pas un juriste.
Code de sortie : 0 si rien ne manque, 1 s'il manque quelque chose, 2 si l'analyse a échoué.
"""
import argparse
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import urllib.robotparser
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

VERSION = "0.1.0"
AGENT = f"en-regle/{VERSION}"
TAILLE_MAX = 3_000_000
OK, MANQUE, VERIFIER, SANS_OBJET = "ok", "manque", "a_verifier", "sans_objet"

ECOMMERCE = "https://entreprendre.service-public.gouv.fr/vosdroits/F23455"
MENTIONS = "https://entreprendre.service-public.gouv.fr/vosdroits/F37351"
RETRACTATION = "https://www.economie.gouv.fr/particuliers/vente-distance-droit-retractation"
MEDIATION = "https://www.economie.gouv.fr/dgccrf/les-fiches-pratiques/la-mediation-de-la-consommation-ce-que-vous-devez-savoir"
RLL = "https://eur-lex.europa.eu/eli/reg/2024/3228/oj/fra"

PAGES_UTILES = re.compile(
    r"mention|legal|cgv|conditions|vente|confidential|privacy|donnees|rgpd|cookie|retract|renonc|retour"
    r"|rembours|mediat|contact|propos|garantie|livraison|faq|aide|resili")
TRACEURS = {
    "Google Analytics ou Tag Manager": r"googletagmanager\.com|google-analytics\.com",
    "Meta Pixel": r"connect\.facebook\.net",
    "TikTok Pixel": r"analytics\.tiktok\.com",
    "Hotjar": r"static\.hotjar\.com",
    "Microsoft Clarity": r"clarity\.ms",
}


class Echec(Exception):
    """L'analyse ne peut pas se faire."""


def simplifier(texte):
    """Minuscules sans accents, un caractère pour un caractère : les positions restent celles du texte."""
    return "".join("'" if c == "’" else unicodedata.normalize("NFKD", c)[0].lower()[0] for c in texte)


class Page(HTMLParser):
    """Texte visible, liens, boutons, scripts et cases cochées d'une page HTML."""

    BLOCS = {"p", "div", "li", "br", "td", "tr", "h1", "h2", "h3", "h4", "section", "footer", "address", "dt", "dd"}

    def __init__(self, adresse, html):
        super().__init__(convert_charrefs=True)
        self.adresse = adresse
        self.morceaux, self.liens, self.boutons, self.scripts, self.cochees = [], [], [], [], 0
        self._ignore, self._script, self._pile = 0, False, []
        self.feed(html)
        self.close()
        for genre, cible, texte in self._pile:
            self._ranger(genre, cible, texte)
        self.texte = re.sub(r"\s+", " ", unicodedata.normalize("NFC", "".join(self.morceaux))).strip()

    def handle_starttag(self, nom, attributs):
        a = {k: v or "" for k, v in attributs}
        if nom in ("script", "style", "template"):
            self._ignore += 1
            self._script = nom == "script"
            if a.get("src"):
                self.scripts.append(a["src"])
        if nom in self.BLOCS:
            self.morceaux.append(" ")
        if nom in ("a", "button"):
            self._pile.append((nom, a.get("href", ""), [a.get("aria-label", "") + " "]))
        if nom == "input":
            genre = a.get("type", "").lower()
            if genre in ("submit", "button"):
                self.boutons.append(a.get("value", ""))
            if genre == "checkbox" and "checked" in a:
                self.cochees += 1

    def handle_endtag(self, nom):
        if nom in ("script", "style", "template"):
            self._ignore = max(0, self._ignore - 1)
            self._script = False
        if nom in self.BLOCS:
            self.morceaux.append(" ")
        if nom in ("a", "button"):
            for i in range(len(self._pile) - 1, -1, -1):
                if self._pile[i][0] == nom:
                    self._ranger(*self._pile.pop(i))
                    break

    def handle_data(self, donnees):
        if self._ignore:
            if self._script:
                self.scripts.append(donnees)
            return
        self.morceaux.append(donnees)
        for _, _, texte in self._pile:
            texte.append(donnees)

    def _ranger(self, genre, cible, texte):
        libelle = re.sub(r"\s+", " ", unicodedata.normalize("NFC", "".join(texte))).strip()
        if genre == "a":
            self.liens.append((cible, libelle))
        else:
            self.boutons.append(libelle)


def hote(adresse):
    return (urlsplit(adresse).hostname or "").removeprefix("www.")


def telecharger(adresse):
    demande = urllib.request.Request(adresse, headers={"User-Agent": AGENT, "Accept": "text/html"})
    with urllib.request.urlopen(demande, timeout=20) as r:
        if "html" not in r.headers.get_content_type():
            return r.geturl(), ""
        jeu = r.headers.get_content_charset() or "utf-8"
        corps = r.read(TAILLE_MAX)
    try:
        return r.geturl(), corps.decode(jeu, "replace")
    except LookupError:
        return r.geturl(), corps.decode("utf-8", "replace")


def lire_robots(accueil):
    robots = urllib.robotparser.RobotFileParser()
    try:
        demande = urllib.request.Request(urljoin(accueil, "/robots.txt"), headers={"User-Agent": AGENT})
        with urllib.request.urlopen(demande, timeout=10) as r:
            robots.parse(r.read(500_000).decode("utf-8", "replace").splitlines())
    except (OSError, ValueError):
        robots.parse([])
    return robots


def visiter(accueil, maximum, pause):
    """Lit l'accueil, puis les pages du même site dont le lien évoque une mention légale."""
    robots = lire_robots(accueil)
    file, vues, pages, illisibles = [accueil], set(), [], []
    while file and len(vues) < maximum:
        adresse = file.pop(0)
        if adresse in vues:
            continue
        vues.add(adresse)
        if not robots.can_fetch(AGENT, adresse):
            illisibles.append(f"{adresse} (interdite aux robots)")
            continue
        if len(vues) > 1:
            time.sleep(pause)
        try:
            finale, html = telecharger(adresse)
        except (OSError, ValueError) as e:
            if not pages and adresse == accueil:
                raise Echec(f"Page d'accueil illisible : {e}") from e
            illisibles.append(f"{adresse} ({e})")
            continue
        if not pages and adresse == accueil:
            site = hote(finale)
        elif hote(finale) != site:
            continue
        vues.add(finale)
        page = Page(finale, html)
        pages.append(page)
        for cible, libelle in page.liens:
            try:
                lien = urldefrag(urljoin(finale, cible.strip()))[0]
                interne = lien.startswith(("http://", "https://")) and hote(lien) == site
            except ValueError:
                continue
            if interne and lien not in vues and lien not in file and PAGES_UTILES.search(
                    simplifier(libelle + " " + urlsplit(lien).path)):
                file.append(lien)
    if not pages:
        raise Echec("Aucune page lisible : " + " ; ".join(illisibles))
    return pages, illisibles


def lire_disque(chemin):
    fichiers = [chemin] if chemin.is_file() else sorted(chemin.rglob("*.htm*"))
    if not fichiers:
        raise Echec(f"Aucun fichier HTML dans {chemin}.")
    return [Page(str(f), f.read_text("utf-8", "replace")) for f in fichiers], []


def siren_valide(chiffres):
    """Contrôle de Luhn sur les neuf chiffres du SIREN."""
    somme = 0
    for i, c in enumerate(reversed(chiffres[:9])):
        n = int(c) * (1 + i % 2)
        somme += n - 9 if n > 9 else n
    return len(chiffres) >= 9 and somme % 10 == 0 and int(chiffres[:9]) > 0


class Site:
    def __init__(self, pages):
        self.pages = pages
        self.textes = [(p.adresse, simplifier(p.texte)) for p in pages]

    def trouver(self, motif, exact=False):
        """Premier passage qui correspond, avec un extrait et sa page. exact : respecte majuscules et accents."""
        for page, (_, simple) in zip(self.pages, self.textes):
            m = re.search(motif, page.texte if exact else simple)
            if m:
                return {"extrait": page.texte[max(0, m.start() - 30):m.end() + 50].strip(), "page": page.adresse}
        return None

    def libelle(self, motif, liens=True):
        """Premier lien ou bouton dont le libellé correspond."""
        for p in self.pages:
            for texte in ([t for _, t in p.liens] if liens else []) + p.boutons:
                if re.search(motif, simplifier(texte)):
                    return {"extrait": texte[:120], "page": p.adresse}
        return None


def controler(site, sur_mesure=False):
    points = []

    def noter(cle, titre, statut, conseil, source, preuve=None):
        points.append({"cle": cle, "titre": titre, "statut": statut, "conseil": "" if statut == OK else conseil,
                       "source": source, "preuve": preuve})

    def exiger(cle, titre, preuve, conseil, source, sinon=MANQUE):
        noter(cle, titre, OK if preuve else sinon, conseil, source, preuve)

    exiger("forme", "Forme juridique",
           site.trouver(r"\bentrepreneure? individuel(le)?\b|\bentreprise individuelle\b|micro-?entrepr"
                        r"|societe (par actions|a responsabilite|anonyme|cooperative|en nom collectif)")
           or site.trouver(r"\b(EI|SASU?|SARL|EURL|SNC|SCOP|SA au capital|S\.A\.S\.|S\.A\.R\.L\.)(?!\w)", exact=True),
           "Un indépendant écrit son nom et son prénom suivis de « EI ». Une société indique sa forme et son capital.", MENTIONS)

    trouves = [(p, m) for p in site.textes
               for m in re.finditer(r"\b(?:siren|siret|rcs|rne)\b\D{0,40}?(\d(?:[ .]?\d){8,13})(?!\d)", p[1])]
    bons = [(p, m) for p, m in trouves if siren_valide(re.sub(r"\D", "", m[1]))]
    if bons or not trouves:
        preuve = {"extrait": bons[0][1][0], "page": bons[0][0][0]} if bons else None
        exiger("siren", "Numéro SIREN ou SIRET", preuve, "Ajoutez le numéro d'immatriculation de l'entreprise.", MENTIONS)
    else:
        noter("siren", "Numéro SIREN ou SIRET", MANQUE, "Le numéro affiché n'existe pas : sa clé de contrôle est fausse.",
              MENTIONS, {"extrait": trouves[0][1][0], "page": trouves[0][0][0]})

    exiger("adresse", "Adresse postale", site.trouver(r"\b(?:0[1-9]|[1-8]\d|9[0-8])\d{3},? \(?(?!euros?\b|eur\b|clients?\b|produits?\b|avis\b|km\b)[a-z]{2,}"),
           "Affichez l'adresse de l'entreprise, avec le code postal et la ville.", MENTIONS)
    mail = site.trouver(r"[\w.+-]+@[\w-]+\.[a-z]{2,}") or next(
        ({"extrait": c, "page": p.adresse} for p in site.pages for c, _ in p.liens if c.lower().startswith("mailto:")), None)
    exiger("email", "Adresse e-mail", mail, "Affichez une adresse e-mail de contact.", MENTIONS)
    tel = site.trouver(r"(?<![\d.])(?:\+33 ?(?:\(0\) ?)?|0033 ?|0)[1-9](?:[ .-]?\d{2}){4}(?!\d)") or next(
        ({"extrait": c, "page": p.adresse} for p in site.pages for c, _ in p.liens if c.lower().startswith("tel:")), None)
    exiger("telephone", "Numéro de téléphone", tel, "Affichez un numéro de téléphone.", MENTIONS)
    exiger("hebergeur", "Hébergeur du site", site.trouver(r"\bheberge(ur|ment|e par|e chez)\b"),
           "Indiquez le nom, l'adresse et le téléphone de l'hébergeur.", MENTIONS)
    exiger("tva", "TVA", site.trouver(r"\bfr ?[0-9a-z]{2} ?\d{3} ?\d{3} ?\d{3}\b|tva non applicable"),
           "Si l'entreprise a un numéro de TVA, affichez-le.", MENTIONS, VERIFIER)

    exiger("cgv", "Conditions générales de vente",
           site.trouver(r"conditions generales de vente|\bcgv\b") or site.libelle(r"conditions generales de vente|\bcgv\b"),
           "Les conditions générales de vente doivent être accessibles sur le site.", ECOMMERCE)
    exiger("mediateur", "Médiateur de la consommation", site.trouver(r"\bmediat(eur|ion|rice)\b"),
           "Donnez le nom et les coordonnées du médiateur auquel le client peut s'adresser.", MEDIATION)
    exiger("garantie", "Garantie légale", site.trouver(r"garanties? legales?|garantie de conformite|vices? caches?"),
           "Rappelez la garantie légale de conformité et celle des vices cachés.", ECOMMERCE)
    exiger("commande", "Bouton de paiement",
           site.libelle(r"obligation de paiement|commander et payer|payer (ma|la) commande", liens=False),
           "L'outil n'ouvre pas le panier. Vérifiez que le dernier bouton annonce le paiement, "
           "par exemple « Commande avec obligation de paiement ».", ECOMMERCE, VERIFIER)

    droit = site.trouver(r"retractation|droit de renoncer")
    exiger("retractation", "Information sur la rétractation", droit,
           "Expliquez le délai de 14 jours, ou l'exception si vos produits sont personnalisés.", ECOMMERCE)
    bouton = site.libelle(r"renoncer (au|a mon|a ce|a un) contrat|\bretracter\b|(exercer|demande|declar|formulaire|bouton).{0,25}retractation"
                          r"|retractation en ligne")
    if bouton or not sur_mesure:
        exiger("fonction_retractation", "Fonction de rétractation en ligne", bouton,
               "Obligatoire depuis le 19 juin 2026 : un lien ou un bouton gratuit, tel que « Renoncer au contrat ici », "
               "puis une étape de confirmation et un accusé de réception. S'il se trouve dans l'espace client, "
               "l'outil ne le voit pas.", RETRACTATION)
    else:
        noter("fonction_retractation", "Fonction de rétractation en ligne", SANS_OBJET,
              "Produits déclarés sur mesure. L'exception ne vaut que pour les objets nettement personnalisés "
              "(article L221-28, 3°).", RETRACTATION)

    exiger("confidentialite", "Politique de confidentialité",
           site.trouver(r"(politique|charte) (de |sur la )?(confidentialite|protection|donnees|vie privee)|donnees personnelles|\brgpd\b"),
           "Expliquez quelles données sont collectées, pourquoi, combien de temps, et les droits du client.", ECOMMERCE)
    code = " ".join(s for p in site.pages for s in p.scripts)
    traceurs = [nom for nom, motif in TRACEURS.items() if re.search(motif, code)]
    if traceurs:
        noter("traceurs", "Traceurs", VERIFIER, "Présents dans le code : " + ", ".join(traceurs)
              + ". Vérifiez qu'ils attendent l'accord du visiteur.", ECOMMERCE)
    cochees = [p.adresse for p in site.pages if p.cochees]
    if cochees:
        noter("cases", "Cases cochées d'avance", VERIFIER,
              "Une case qui vaut accord ne doit pas être cochée d'avance.", ECOMMERCE, {"extrait": "", "page": cochees[0]})
    if site.trouver(r"\babonnement"):
        exiger("resiliation", "Résiliation en ligne", site.libelle(r"resili"),
               "Le site parle d'abonnement. S'il en vend, un lien « Résilier votre contrat » est obligatoire.",
               ECOMMERCE, VERIFIER)
    rll = next(({"extrait": c, "page": p.adresse} for p in site.pages for c, _ in p.liens
                if "ec.europa.eu/consumers/odr" in c), None) or site.trouver(r"ec\.europa\.eu/consumers/odr")
    if rll:
        noter("rll", "Lien européen périmé", MANQUE,
              "La plateforme européenne de règlement des litiges a fermé le 20 juillet 2025. Retirez ce lien.", RLL, rll)

    if sum(len(t) for _, t in site.textes) < 400:
        for p in points:
            if p["statut"] == MANQUE:
                p["statut"] = VERIFIER
    return points


def analyser(cible, sur_mesure=False, pages=25, pause=0.5):
    if re.match(r"https?://", cible):
        lues, illisibles = visiter(cible, pages, pause)
    elif Path(cible).exists():
        lues, illisibles = lire_disque(Path(cible))
    else:
        raise Echec("Donnez une adresse qui commence par https:// ou le chemin d'un fichier ou d'un dossier.")
    site = Site(lues)
    return {"cible": cible, "version": VERSION, "pages": [p.adresse for p in lues], "illisibles": illisibles,
            "peu_de_texte": sum(len(t) for _, t in site.textes) < 400, "points": controler(site, sur_mesure)}


def afficher(r):
    lignes = [f"En règle : {r['cible']} ({len(r['pages'])} page(s) lue(s))", ""]
    if r["peu_de_texte"]:
        lignes += ["Presque aucun texte trouvé. Le site s'affiche sans doute avec JavaScript, que l'outil n'exécute pas.",
                   "Enregistrez les pages depuis votre navigateur, puis analysez le dossier.", ""]
    for statut, titre in ((MANQUE, "À CORRIGER"), (VERIFIER, "À VÉRIFIER"), (SANS_OBJET, "SANS OBJET"), (OK, "TROUVÉ")):
        points = [p for p in r["points"] if p["statut"] == statut]
        if not points:
            continue
        lignes.append(f"{titre} ({len(points)})")
        for p in points:
            lignes.append(f"  - {p['titre']}" + (f" : {p['conseil']}" if p["conseil"] else ""))
            if p["preuve"]:
                lignes.append("      " + " | ".join(filter(None, (p["preuve"]["extrait"], p["preuve"]["page"]))))
            if statut != OK:
                lignes.append(f"      {p['source']}")
        lignes.append("")
    if r["illisibles"]:
        lignes += ["Pages non lues :"] + [f"  - {a}" for a in r["illisibles"]] + [""]
    lignes.append("« Trouvé » veut dire que les mots sont là, pas que le texte est juste. Ceci n'est pas un avis juridique.")
    return "\n".join(lignes)


def main(arguments=None):
    a = argparse.ArgumentParser(prog="en_regle", description="Contrôle les mentions obligatoires d'une boutique en ligne française.")
    a.add_argument("cible", help="adresse du site, fichier HTML ou dossier")
    a.add_argument("--sur-mesure", action="store_true", help="tous les produits sont personnalisés pour le client")
    a.add_argument("--json", action="store_true", help="résultat en JSON")
    a.add_argument("--pages", type=int, default=25, help="nombre maximum de pages lues (25)")
    a.add_argument("--pause", type=float, default=0.5, help="secondes entre deux pages (0.5)")
    a.add_argument("--version", action="version", version=VERSION)
    o = a.parse_args(arguments)
    try:
        r = analyser(o.cible, o.sur_mesure, max(1, o.pages), max(0, o.pause))
    except Echec as e:
        print(f"Analyse impossible. {e}", file=sys.stderr)
        return 2
    print(json.dumps(r, ensure_ascii=False, indent=2) if o.json else afficher(r))
    return int(any(p["statut"] == MANQUE for p in r["points"]))


if __name__ == "__main__":
    sys.exit(main())
