import unittest

from app.services.sigef_document import format_sigef_document


class SigefDocumentTests(unittest.TestCase):
    def test_cpf_and_cnpj_use_sigef_mask(self):
        # A macro da planilha SIGEF recusa CPF com tamanho diferente de 14 caracteres.
        self.assertEqual(format_sigef_document("73268070272"), "732.680.702-72")
        self.assertEqual(format_sigef_document("732.680.702-72"), "732.680.702-72")
        self.assertEqual(len(format_sigef_document("73268070272")), 14)
        self.assertEqual(format_sigef_document("11222333000181"), "11.222.333/0001-81")
        self.assertEqual(format_sigef_document("123"), "123")


if __name__ == "__main__":
    unittest.main()
