import pytest
from fastapi.testclient import TestClient

from radar_editais import api
from radar_editais.busca import Achado, EditalAchado

ID = "01223632000187-1-000001-2027"


@pytest.fixture
def cliente(monkeypatch):
    def edital(e):
        if e != ID:
            raise api.HTTPException(404, "edital não encontrado")
        return {"id": e, "objeto": "cadeiras", "orgao": "o", "municipio": "m", "uf": "SP"}

    monkeypatch.setattr(api, "_edital", edital)
    monkeypatch.setattr(api, "buscar_editais", lambda q, k: [EditalAchado(ID, q, "o", "SP", 1.0, 3, "t")])
    monkeypatch.setattr(api, "obter_llm", lambda: None)
    monkeypatch.setattr(api, "buscar", lambda q, *a, **kw: [Achado(1, ID, 0, "Edital", 3, q, 1.0)])
    monkeypatch.setattr(api, "analisar", lambda llm, e, perfil, campos: {"perfil": perfil, "campos": campos})
    return TestClient(api.app)


def test_busca(cliente):
    r = cliente.get(f"/editais/{ID}/busca", params={"q": "valor total"})
    assert r.status_code == 200
    assert r.json()[0]["pagina"] == 3
    assert cliente.get("/busca", params={"q": "cadeiras"}).json()[0]["id"] == ID


@pytest.mark.parametrize(("url", "codigo"), [
    (f"/editais/{ID}/busca?q=ab", 422), (f"/editais/{ID}/busca?q=abc&k=500", 422),
    ("/editais/qualquer-coisa/busca?q=abc", 422), (f"/editais/{ID[:-1]}8/busca?q=abc", 404)])
def test_entradas_invalidas(cliente, url, codigo):
    assert cliente.get(url).status_code == codigo


def test_analise(cliente):
    r = cliente.post(f"/editais/{ID}/analise", json={"perfil": {"ramo": "móveis de escritório"}, "campos": ["processo"]})
    assert r.status_code == 200
    assert r.json()["perfil"]["porte"] == "demais"
    assert r.json()["objeto"] == "cadeiras"
    assert cliente.post(f"/editais/{ID}/analise", json={"campos": ["senha"]}).status_code == 422
