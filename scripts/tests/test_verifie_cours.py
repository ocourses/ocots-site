"""Tests de scripts/verifie-cours.py : les tests d'un cours rejoués avec le socle.

    python3 -m unittest discover -s scripts/tests

Les vrais cours sont dans des dépôts privés : ici, un cours écrit par le test, avec
ses propres tests node. Le script doit les voir réussir avec le socle quand le socle
fait ce que faisait la copie du cours, et signaler un test perdu sinon.
"""

import contextlib
import importlib.machinery
import importlib.util
import io
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

DOSSIER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DOSSIER))
chargeur = importlib.machinery.SourceFileLoader("verifie_cours", str(DOSSIER / "verifie-cours.py"))
spec = importlib.util.spec_from_loader("verifie_cours", chargeur)
vc = importlib.util.module_from_spec(spec)
chargeur.exec_module(vc)

COMMUN = """// Copie d'une brique reprise par le socle.
export function choixRadios(parent) {
  return parent === undefined ? 'copie du cours' : parent;
}

// Propre au cours :
// le double.
export function simule(x) {
  return 2 * x;
}

export const ECHELLE = 3;
"""

TESTS = """import test from 'node:test';
import assert from 'node:assert';
import { simule, ECHELLE, choixRadios } from '../js/illustrations/commun.js';

test('simule double', () => assert.equal(simule(2), 4));
test('échelle', () => assert.equal(ECHELLE, 3));
test('la brique existe', () => assert.equal(typeof choixRadios, 'function'));
"""

PROPRE = {"essai": {"imports": [], "briques": [], "blocs": ["simule", "ECHELLE"]}}


class Bloc(unittest.TestCase):
    def test_fonction_avec_ses_commentaires(self):
        self.assertEqual(vc.bloc(COMMUN, "simule"),
                         "// Propre au cours :\n// le double.\n"
                         "export function simule(x) {\n  return 2 * x;\n}\n")

    def test_constante_sur_une_ligne(self):
        self.assertEqual(vc.bloc(COMMUN, "ECHELLE"), "export const ECHELLE = 3;\n")

    def test_nom_exact(self):
        self.assertTrue(vc.bloc(COMMUN + "function simuleTout() {\n}\n", "simule")
                        .startswith("// Propre au cours"))

    def test_bloc_introuvable(self):
        with self.assertRaisesRegex(SystemExit, "bloc introuvable dans commun.js du cours : absent"):
            vc.bloc(COMMUN, "absent")


class Facade(unittest.TestCase):
    def test_reexporte_le_socle_et_garde_le_propre(self):
        propre = {"essai": {"imports": ["import { rk4 } from '../core/ode.js';"],
                            "briques": ["glisse", "choixRadios"], "blocs": ["simule"]}}
        with unittest.mock.patch.dict(vc.PROPRE, propre):
            texte = vc.facade("essai", COMMUN)
        self.assertEqual(texte.split("\n\n")[0], "\n".join([
            "export * from '../briques/commun.js';",
            "import { rk4 } from '../core/ode.js';",
            "import { glisse, choixRadios } from '../briques/commun.js';"]))
        self.assertIn("export function simule(x)", texte)
        self.assertNotIn("copie du cours", texte)

    def test_chaque_cours_reel_a_sa_description(self):
        self.assertEqual(set(vc.PROPRE), set(vc.SITES))


class Verifie(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="verifie-test-"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.site = self.d / "site"
        for chemin, texte in {"package.json": '{"type": "module"}\n',
                              "js/illustrations/commun.js": COMMUN,
                              "tests/cours.test.js": TESTS}.items():
            (self.site / chemin).parent.mkdir(parents=True, exist_ok=True)
            (self.site / chemin).write_text(texte)

    def verifier(self):
        out = io.StringIO()
        with unittest.mock.patch.dict(vc.PROPRE, PROPRE), contextlib.redirect_stdout(out):
            ok = vc.verifie("essai", self.site)
        return ok, out.getvalue().splitlines()

    def test_tests_lus_dans_la_sortie_tap(self):
        (self.site / "tests/echec.test.js").write_text(
            "import test from 'node:test';\nimport assert from 'node:assert';\n"
            "test('rate', () => assert.fail());\ntest('saute', { skip: true }, () => {});\n")
        reussis, echecs = vc.tests_reussis(self.site)
        self.assertEqual(reussis, {"simule double", "échelle", "la brique existe", "saute"})
        self.assertEqual(echecs, {"rate"})

    def test_le_socle_fait_ce_que_faisait_la_copie(self):
        self.assertEqual(self.verifier(), (True, [
            "essai : 3 tests avant, 3 après, 0 manquant(s), 0 nouvel(aux) échec(s)"]))
        self.assertEqual((self.site / "js/illustrations/commun.js").read_text(), COMMUN)

    def test_un_test_qui_tenait_a_la_copie_est_signale(self):
        with open(self.site / "tests/cours.test.js", "a") as fh:
            fh.write("test('comportement de la copie', () => "
                     "assert.equal(choixRadios(), 'copie du cours'));\n")
        ok, lignes = self.verifier()
        self.assertFalse(ok)
        self.assertEqual(lignes, [
            "essai : 4 tests avant, 3 après, 1 manquant(s), 1 nouvel(aux) échec(s)",
            "   - comportement de la copie"])

    def test_un_echec_deja_present_n_est_pas_nouveau(self):
        (self.site / "tests/echec.test.js").write_text(
            "import test from 'node:test';\nimport assert from 'node:assert';\n"
            "test('déjà rouge', () => assert.fail());\n")
        self.assertTrue(self.verifier()[0])


if __name__ == "__main__":
    unittest.main()
