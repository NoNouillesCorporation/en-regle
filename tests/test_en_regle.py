import contextlib
import functools
import http.server
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import en_regle as er

COMPLET = """<html><body><p>Camille Exemple, EI. SIREN 732 829 320. 1 rue du Port, 14000 Caen.
bonjour@exemple.fr, 02 31 00 00 00. TVA non applicable.</p>
<p>Hébergeur : Exemple Hébergement, 2 rue du Port, 14000 Caen, 02 31 00 00 01.</p>
<p>Conditions générales de vente. Garantie légale de conformité. Médiateur de la consommation : Exemple.
Droit de rétractation de 14 jours. Politique de confidentialité : vos données servent à livrer la commande.</p>
<a href="/renoncer">Renoncer au contrat ici</a><button>Commande avec obligation de paiement</button></body></html>"""


def controle(html, **options):
    return {p["cle"]: p for p in er.controler(er.Site([er.Page("essai", html)]), **options)}


class Controles(unittest.TestCase):
    def test_site_complet(self):
        self.assertEqual({p["statut"] for p in controle(COMPLET).values()}, {er.OK})

    def test_chaque_oubli_est_vu(self):
        for cle, texte in {"forme": ", EI", "siren": "SIREN 732 829 320", "telephone": "02 31 00 00 0",
                           "email": "bonjour@exemple.fr", "mediateur": "Médiateur", "garantie": "Garantie légale de conformité",
                           "retractation": "rétractation", "cgv": "Conditions générales de vente",
                           "fonction_retractation": "Renoncer au contrat ici",
                           "confidentialite": "Politique de confidentialité"}.items():
            with self.subTest(cle):
                self.assertIn(texte, COMPLET)
                self.assertEqual(controle(COMPLET.replace(texte, "zzz"))[cle]["statut"], er.MANQUE)

    def test_siren_faux(self):
        p = controle(COMPLET.replace("732 829 320", "732 829 321"))["siren"]
        self.assertEqual(p["statut"], er.MANQUE)
        self.assertIn("clé de contrôle", p["conseil"])

    def test_sur_mesure(self):
        html = COMPLET.replace("Renoncer au contrat ici", "Contact")
        self.assertEqual(controle(html, sur_mesure=True)["fonction_retractation"]["statut"], er.SANS_OBJET)

    def test_parler_de_retractation_ne_suffit_pas(self):
        html = COMPLET.replace("Renoncer au contrat ici", "En savoir plus sur le droit de rétractation")
        self.assertEqual(controle(html)["fonction_retractation"]["statut"], er.MANQUE)

    def test_lien_europeen_traceur_case_abonnement(self):
        html = COMPLET + """<a href="https://ec.europa.eu/consumers/odr/">RLL</a><p>Abonnement mensuel</p>
        <input type="checkbox" checked><script src="https://www.googletagmanager.com/gtag/js"></script>"""
        r = controle(html)
        self.assertEqual(r["rll"]["statut"], er.MANQUE)
        for cle in ("traceurs", "cases", "resiliation"):
            self.assertEqual(r[cle]["statut"], er.VERIFIER)

    def test_le_code_ne_compte_pas_comme_texte(self):
        self.assertNotIn("mediateur", er.simplifier(er.Page("x", "<script>var a='médiateur'</script>").texte))

    def test_mots_courants_ne_comptent_pas(self):
        html = COMPLET.replace(", EI", ". Et si elle trouvait sa place ? Déjà 12000 clients")
        self.assertEqual(controle(html)["forme"]["statut"], er.MANQUE)
        html = html.replace("14000 Caen", "Caen")
        self.assertEqual(controle(html)["adresse"]["statut"], er.MANQUE)

    def test_extrait_garde_le_texte_original(self):
        self.assertIn("Médiateur", controle(COMPLET)["mediateur"]["preuve"]["extrait"])

    def test_page_vide_ne_condamne_pas(self):
        self.assertNotIn(er.MANQUE, {p["statut"] for p in controle("<div id=app></div>").values()})


class Visite(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory()
        racine = Path(self.dossier.name)
        (racine / "index.html").write_text(
            '<a href="/legal.html">Mentions légales</a><a href="/produit.html">Tasse</a>'
            '<a href="http://autre.invalid/cgv">CGV</a><a href="/prive/cgv.html">CGV privées</a>'
            '<a href="http://[cassé/cgv">CGV</a><a href="/absent-cgv.html">CGV</a>', "utf-8")
        (racine / "legal.html").write_text(COMPLET, "utf-8")
        (racine / "produit.html").write_text("Tasse", "utf-8")
        (racine / "robots.txt").write_text("User-agent: *\nDisallow: /prive/\n")

        class Muet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

        self.serveur = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Muet, directory=racine))
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.serveur.server_port}"

    def tearDown(self):
        self.serveur.shutdown()
        self.serveur.server_close()
        self.dossier.cleanup()

    def test_suit_les_bons_liens(self):
        r = er.analyser(self.base, pause=0)
        self.assertEqual(r["pages"], [self.base, self.base + "/legal.html"])
        self.assertEqual(len(r["illisibles"]), 3, r["illisibles"])
        self.assertNotIn(er.MANQUE, {p["statut"] for p in r["points"]})

    def lancer(self, *arguments):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(io.StringIO()):
            return er.main(list(arguments)), sortie.getvalue()

    def test_codes_de_sortie_et_json(self):
        code, texte = self.lancer(self.dossier.name + "/legal.html", "--json")
        self.assertEqual((code, json.loads(texte)["version"]), (0, er.VERSION))
        self.assertEqual(self.lancer(self.base + "/produit.html", "--pause", "0")[0], 0)
        self.assertEqual(self.lancer("introuvable")[0], 2)
        self.assertEqual(self.lancer(self.base + "/rien.html")[0], 2)


if __name__ == "__main__":
    unittest.main()
