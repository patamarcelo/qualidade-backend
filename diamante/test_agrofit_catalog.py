from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from diamante.models import AgrofitProduto
from diamante.services.agrofit import AgrofitError, _build_products, search_products


ROW = {
    "numero_registro": "1234",
    "marca_comercial": ["Glifó Exemplo", "Outra Marca"],
    "classe_categoria_agronomica": ["Herbicida"],
    "formulacao": "WG - Grânulos Dispersíveis em Água",
    "ingrediente_ativo": ["glifosato"],
    "campo_futuro": {"detalhes": [1, 2]},
}


class CatalogBuildTests(SimpleTestCase):
    def test_preserves_payload(self):
        product = _build_products([ROW], timezone.now())[0]
        self.assertEqual(product.dados_completos, ROW)
        self.assertIn("glifo exemplo", product.busca_normalizada)

    def test_duplicate_rejected(self):
        with self.assertRaises(AgrofitError):
            _build_products([ROW, ROW], timezone.now())


class CatalogSearchTests(TestCase):
    @patch("diamante.services.agrofit.requests.get")
    @patch("diamante.services.agrofit.requests.post")
    def test_search_local_only(self, post, get):
        AgrofitProduto.objects.bulk_create(_build_products([ROW], timezone.now()))
        results = search_products("GLIFO")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["produto"], "Glifó Exemplo")
        self.assertEqual(results[0]["unidade_medida"], "kg_ha")
        post.assert_not_called()
        get.assert_not_called()
        AgrofitProduto.objects.update(ativo=False)
        with self.assertRaises(AgrofitError):
            search_products("GLIFO")
