"""Límites entre módulos y marca de origen en el código."""
import ast
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SERVICIOS = sorted(p.name for p in (RAIZ / "services").iterdir() if (p / "__init__.py").exists())
pytestmark = pytest.mark.compuerta


def _importados(ruta: Path) -> set[str]:
    salida = set()
    for nodo in ast.walk(ast.parse(ruta.read_text("utf-8"))):
        if isinstance(nodo, ast.Import):
            salida |= {a.name for a in nodo.names}
        elif isinstance(nodo, ast.ImportFrom):
            assert nodo.level <= 1, f"{ruta}: importación relativa hacia otro servicio"
            if nodo.level == 0:
                salida.add(nodo.module or "")
    return salida


def test_estan_los_siete_servicios():
    assert SERVICIOS == ["ambiente", "calidad", "energia", "enlace", "estacion", "panel",
                         "sensores"]


@pytest.mark.parametrize("servicio", SERVICIOS)
def test_un_servicio_solo_importa_contracts(servicio):
    propios = {"composicion", "vivo", "firmware", "simular", "evals", "sim_referencia"}
    for ruta in (RAIZ / "services" / servicio).rglob("*.py"):
        for m in _importados(ruta):
            assert m.split(".")[0] not in propios, f"{ruta} importa {m}"
            if m.startswith("services"):
                assert m.startswith(f"services.{servicio}"), f"{ruta} importa {m}"


def test_nadie_usa_la_hora_real():
    """Todo depende del reloj virtual. Solo el panel mide tiempo real, para la velocidad."""
    for ruta in [RAIZ / "composicion.py", *(RAIZ / "services").rglob("*.py")]:
        texto = ruta.read_text("utf-8")
        assert "time.time(" not in texto and ".now(" not in texto, ruta
