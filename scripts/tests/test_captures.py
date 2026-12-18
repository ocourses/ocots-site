"""Tests de scripts/captures.py : les pages à capturer et la comparaison avant/après.

    python3 -m unittest discover -s scripts/tests

`prendre` lance Chrome ; ses tests sont ceux de navigateur.py. Ici, la liste des
pages et `comparer`, avec un faux `compare` (ImageMagick) en tête du PATH : il
répond l'écart que le test a fixé pour chaque paire d'images.
"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from argparse import Namespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import captures  # noqa: E402

FAUX_COMPARE = """#!/usr/bin/env python3
import json, os, sys
b = os.path.basename(os.path.dirname(sys.argv[-2]))
page = os.path.basename(sys.argv[-3])
ecarts = json.loads(os.environ["ECARTS"])
sys.stderr.write(str(ecarts.get(f"{page}:{b}", "erreur: images incomparables")))
sys.exit(1)
"""


class Temporaire(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="captures-test-"))
        self.addCleanup(shutil.rmtree, self.d, True)

    def ecrire(self, chemin, texte=""):
        p = self.d / chemin
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texte)
        return p


class Pages(Temporaire):
    def test_entrees_sur_une_ligne(self):
        # Régression : le format du cours minimal ({ id: 'x', …, disponible: true }) donnait
        # l'identifiant du thème, pas celui de l'illustration.
        cat = self.ecrire("cat.js", (
            "export const themes = [\n  {\n    id: 'fonctions',\n    illustrations: [\n"
            "      { id: 'droite', titre: 'Une droite', disponible: true },\n"
            "      { id: 'parabole', disponible: false },\n    ],\n  },\n"
            "  { id: 'integrales', illustrations: [{ id: 'aire', disponible: true }] },\n];\n"))
        self.assertEqual(captures.disponibles(cat), ["droite", "aire"])

    def test_entrees_sur_plusieurs_lignes(self):
        cat = self.ecrire("cat.js", (
            "// `disponible` indique qu'un module existe\n"
            "export const themes = [{\n  id: 'mesure',\n  illustrations: [\n"
            "    {\n      id: 'tribu',\n      titre: 'Tribus',\n      disponible: true,\n    },\n"
            "    {\n      id: 'boreliens',\n      disponible: false,\n    },\n"
            "    {\n      id: 'lebesgue',\n      disponible: true,\n    },\n  ],\n}];\n"))
        self.assertEqual(captures.disponibles(cat), ["tribu", "lebesgue"])

    def test_cours_minimal(self):
        minimal = Path(__file__).resolve().parents[2] / "examples/minimal"
        self.assertEqual(captures.pages(minimal), [
            ("index", "index.html"),
            ("illustration-droite", "illustration.html?id=droite"),
            ("illustration-aire", "illustration.html?id=aire")])

    def test_illustrations_et_exemples(self):
        site = self.d / "site"
        self.ecrire("site/js/illustrations/catalogue.js", "{ id: 'a', disponible: true }\n")
        self.ecrire("site/js/exemples/catalogue.js", "{ id: 'e1', disponible: true }\n")
        self.assertEqual(captures.pages(site), [
            ("index", "index.html"), ("illustration-a", "illustration.html?id=a"),
            ("exemple-e1", "exemple.html?id=e1")])

    def test_site_sans_catalogue(self):
        self.assertEqual(captures.pages(self.d), [("index", "index.html")])


class Comparer(Temporaire):
    """`comparer` avec un faux `compare` : ECARTS donne l'écart de chaque page contre
    la seconde prise de la référence (`bis`) et contre la prise d'après (`apres`)."""

    def setUp(self):
        super().setUp()
        faux = self.ecrire("bin/compare", FAUX_COMPARE)
        faux.chmod(0o755)
        self.path = f"{faux.parent}{os.pathsep}{os.environ['PATH']}"

    def comparer(self, ecarts, pages=("index", "illustration-a"), absentes=()):
        for dossier in ("ref", "bis", "apres"):
            for page in pages:
                if not (dossier == "apres" and page in absentes):
                    self.ecrire(f"{dossier}/{page}.png")
        args = Namespace(reference=self.d / "ref", reference_bis=self.d / "bis",
                         apres=self.d / "apres")
        out = io.StringIO()
        env = {"PATH": self.path, "ECARTS": json.dumps(ecarts)}
        with unittest.mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit) as fin:
            captures.comparer(args)
        return fin.exception.code, out.getvalue().splitlines()

    def test_ecart_dans_le_bruit_et_la_tolerance(self):
        code, lignes = self.comparer({"index.png:bis": 100, "index.png:apres": 120,
                                      "illustration-a.png:bis": 0, "illustration-a.png:apres": 0})
        self.assertEqual(code, 0)
        self.assertEqual(lignes, ["2/2 pages sans écart au-delà du bruit"])

    def test_ecart_au_dela_signale(self):
        code, lignes = self.comparer({"index.png:bis": 100, "index.png:apres": 121,
                                      "illustration-a.png:bis": 0, "illustration-a.png:apres": 0})
        self.assertEqual(code, 1)
        self.assertRegex(lignes[0], r"^index +écart +121 px \(bruit 100\)$")
        self.assertEqual(lignes[-1], "1/2 pages sans écart au-delà du bruit")

    def test_page_absente_apres_signalee(self):
        code, lignes = self.comparer({"index.png:bis": 0, "illustration-a.png:bis": 0},
                                     absentes=("illustration-a",))
        self.assertEqual(code, 1)
        self.assertRegex(lignes[0], r"^illustration-a +écart +-1 px")

    def test_compare_illisible_compte_comme_un_ecart(self):
        code, _ = self.comparer({"index.png:bis": 0, "illustration-a.png:bis": 0,
                                 "illustration-a.png:apres": 0})
        self.assertEqual(code, 1)

    def test_notation_scientifique(self):
        faux = self.ecrire("x/compare", "#!/bin/sh\necho '1.5e+06' >&2\nexit 1\n")
        faux.chmod(0o755)
        with unittest.mock.patch.dict(os.environ, {"PATH": f"{faux.parent}{os.pathsep}{os.environ['PATH']}"}):
            self.assertEqual(captures.ecart(Path("a.png"), Path("b.png")), 1500000)


if __name__ == "__main__":
    unittest.main()
