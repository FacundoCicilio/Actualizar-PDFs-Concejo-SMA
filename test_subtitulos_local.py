import tempfile
import unittest
from pathlib import Path
from unittest import mock

import subtitulos_local as sl

VTT = """WEBVTT
Kind: captions

00:00:10.000 --> 00:00:12.000
la señora Ejemplo, DNI 12

00:00:12.000 --> 00:00:14.000
la señora Ejemplo, DNI 12
millones<00:00:12.500><c> 345</c> mil 678 para

00:00:14.000 --> 00:00:16.000
el rubro kiosco.

01:02:03.000 --> 01:02:05.000
Aprobado por unanimidad la ordenanza número 7900.
"""


class SubtitulosTest(unittest.TestCase):
    def test_tacha_dni_cortado_entre_lineas_y_conserva_tiempos(self):
        segs = sl.frases(sl.leer_vtt(VTT))
        self.assertEqual(segs[0], (10, "la señora Ejemplo, DNI [omitido] para el rubro kiosco."))
        self.assertEqual(segs[1][0], 3723)

    def test_formatos_de_identificador(self):
        for x in ("DNI número 12.345.678", "DNI 12,345,678", "DNI 12 345 678", "CUIT 20 12 34 56 78 guion 9",
                  "D.N.I. 12.345.678", "la licencia de Identidad 12 millones 345 mil 678", "CUIT de Ejemplo es 30-12 345678-9",
                  "DNI 12 millones eh perdón, 13 millones 456,789", "documento\nnacional de identidad 12 millones 345"):
            self.assertNotRegex(sl.tachar(x), r"\d", x)
            self.assertEqual(sl.tachar(x).count("\n"), x.count("\n"))

    def test_no_toca_montos_ni_normas(self):
        x = "un aporte de 42 millones 500 mil pesos según la ordenanza 7900 del 2008"
        self.assertEqual(sl.tachar(x), x)

    def test_resumen_linkea_votacion_y_norma(self):
        r = sl.resumen("abcdefghijk", "Sesión", "20261203", sl.frases(sl.leer_vtt(VTT)))
        self.assertIn("[1:02:03](https://youtube.com/watch?v=abcdefghijk&t=3718s)", r)
        self.assertIn("ordenanza número 7900", r)

    def test_estados(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for bajado, estado in ((("is_live", "20261203", None), "espera"), (("was_live", "20200101", None), "falta"),
                                   (("was_live", "20261203", VTT), "listo")):
                with mock.patch.object(sl, "bajar", return_value=bajado):
                    self.assertEqual(sl.procesar("abcdefghijk", "Sesión", d)[0], estado)
            self.assertEqual(sorted(p.suffix for p in d.iterdir()), [".md", ".txt"])


if __name__ == "__main__":
    unittest.main()
