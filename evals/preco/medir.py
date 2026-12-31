"""Dá para prever o desconto do preço vencedor? Compara um modelo com chutes simples, em pregões mais novos que os do treino.

    uv run --with lightgbm --with scikit-learn python evals/preco/medir.py ajuste   # escolhe o chute e o modelo
    uv run --with lightgbm --with scikit-learn python evals/preco/medir.py teste    # usa a escolha gravada em escolha.json

Critério, fixado antes da coleta: errar pelo menos 10% menos que o melhor chute, com IC 95% que não cruza zero.
"""

import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
from dados import SAIDA, itens
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer

ESCOLHA = Path(__file__).with_name("escolha.json")
RESULTADOS = Path(__file__).parents[1] / "resultados"
CATEGORIAS = ("uf", "esfera", "modo", "materialOuServico", "tipoBeneficio", "itemCategoriaId")
VIZINHOS = 15


def grupo(i: dict, chaves: tuple[str, ...]) -> tuple:
    return tuple(i[k] for k in chaves)


def chute(treino: list[dict], alvo: list[dict], chaves: tuple[str, ...], minimo: int = 30) -> np.ndarray:
    """Mediana do desconto no grupo; grupo com menos de `minimo` itens usa a mediana geral."""
    geral, por = np.median([i["desconto"] for i in treino]), {}
    for i in treino:
        por.setdefault(grupo(i, chaves), []).append(i["desconto"])
    return np.array([np.median(v) if len(v := por.get(grupo(i, chaves), [])) >= minimo else geral for i in alvo])


def tabela(lista: list[dict], codigos: dict) -> np.ndarray:
    linhas = []
    for i in lista:
        unit, qtd = i["valorUnitarioEstimado"], i["quantidade"]
        linhas.append(
            [codigos[k].get(i[k], -1) for k in CATEGORIAS]
            + [np.log(unit), np.log(qtd), np.log(unit * qtd), np.log1p(i["total_estimado"] or 0), np.log1p(i["n_itens"])]
            + [float(bool(i["srp"])), len(i["descricao"]), float(unit == round(unit)), int(i["publicado"][5:7])]
        )
    return np.array(linhas, dtype=np.float64)


def vizinhanca(alvo, va, base, vb, passado: bool) -> np.ndarray:
    """Desconto e preço vencedor dos itens mais parecidos. Nunca do mesmo pregão; no teste, só com resultado já publicado."""
    y = np.array([i["desconto"] for i in base])
    preco = np.log([i["vencedor"] for i in base])
    pregao, orgao = np.array([i["id"] for i in base]), np.array([i["orgao"] for i in base])
    unidade = np.array([(i["unidadeMedida"] or "").strip().lower()[:3] for i in base])
    quando = np.array([i["resultado_em"] or "9999" for i in base])
    linhas = []
    for i, sims in zip(alvo, va @ vb.T, strict=True):
        pode = pregao != i["id"]
        if passado:
            pode &= quando < i["publicado"]
        sims = np.where(pode, sims, -1)
        perto = np.argpartition(-sims, VIZINHOS)[:VIZINHOS]
        peso = np.exp(30 * (sims[perto] - sims[perto].max()))
        iguais = perto[(unidade[perto] == (i["unidadeMedida"] or "").strip().lower()[:3]) & (sims[perto] > 0.9)]
        folga = np.log(i["valorUnitarioEstimado"]) - np.median(preco[iguais]) if len(iguais) else np.nan
        casa = y[pode & (orgao == i["orgao"])]
        da_casa = np.median(casa) if len(casa) >= 3 else np.nan
        media = np.average(y[perto], weights=peso)
        linhas.append((sims[perto].max(), media, np.median(y[perto]), folga, len(iguais), da_casa, len(casa)))
    return np.array(linhas, dtype=np.float64)


def variaveis(treino, vt, alvo, va, usar: str) -> tuple[np.ndarray, np.ndarray]:
    codigos = {k: {v: n for n, v in enumerate(sorted({i[k] for i in treino}, key=str))} for k in CATEGORIAS}
    xt, xa = [tabela(treino, codigos)], [tabela(alvo, codigos)]
    if "texto" in usar:
        frase = lambda i: f"{i['descricao'][:300]} {i['objeto'] or ''}"  # noqa: E731
        tfidf = TfidfVectorizer(min_df=4, sublinear_tf=True, strip_accents="unicode")
        svd = TruncatedSVD(40, random_state=0)
        xt.append(svd.fit_transform(tfidf.fit_transform(map(frase, treino))))
        xa.append(svd.transform(tfidf.transform(map(frase, alvo))))
    if "vizinhos" in usar:
        xt.append(vizinhanca(treino, vt, treino, vt, passado=False))
        xa.append(vizinhanca(alvo, va, treino, vt, passado=True))
    return np.hstack(xt), np.hstack(xa)


def prever(xt, y, xa, objetivo="l1", alfa=0.5, sementes=3) -> np.ndarray:
    saida = []
    for s in range(sementes):
        opcoes = {
            "objective": objetivo, "alpha": alfa, "learning_rate": 0.03, "num_leaves": 15, "min_data_in_leaf": 40,
            "feature_fraction": 0.6, "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 5, "seed": s, "verbose": -1,
        }  # fmt: skip
        dados = lgb.Dataset(xt, y, categorical_feature=list(range(len(CATEGORIAS))))
        saida.append(lgb.train(opcoes, dados, 400).predict(xa))
    return np.mean(saida, axis=0)


def comparar(alvo, erro_a, erro_b, voltas=4000) -> dict:
    """Quanto o erro de b é menor que o de a, em proporção. IC 95% sorteando pregões inteiros."""
    pregoes = np.unique([i["id"] for i in alvo], return_inverse=True)[1]
    soma = [np.bincount(pregoes, e) for e in (erro_a, erro_b)]
    q = np.random.default_rng(0).integers(0, len(soma[0]), (voltas, len(soma[0])))
    ganho = 1 - soma[1][q].sum(1) / soma[0][q].sum(1)
    return {"ganho": 1 - erro_b.sum() / erro_a.sum(), "ic95": np.quantile(ganho, [0.025, 0.975]).tolist()}


CHUTES = {
    "geral": (), "tipo": ("materialOuServico",), "uf": ("uf",), "esfera": ("esfera",),
    "tipo e esfera": ("materialOuServico", "esfera"), "órgão": ("orgao",), "benefício": ("tipoBeneficio",),
}  # fmt: skip
MODELOS = ("tabela", "tabela+texto", "tabela+vizinhos", "tabela+texto+vizinhos")


def curva(treino, vt, alvo, va, usar, verdade, erro_chute) -> dict:
    """Ganho sobre o chute treinando com parte dos pregões. Se não sobe, mais dados não resolvem."""
    pregoes, ganhos = sorted({i["id"] for i in treino}), {}
    for fatia in (0.25, 0.5, 1):
        dentro = set(np.random.default_rng(0).choice(pregoes, int(fatia * len(pregoes)), replace=False))
        q = np.array([i["id"] in dentro for i in treino])
        xt, xa = variaveis(treino, vt, alvo, va, usar)
        previsto = prever(xt[q], np.array([i["desconto"] for i in treino])[q], xa)
        ganhos[str(fatia)] = 1 - np.abs(verdade - previsto).sum() / erro_chute.sum()
    return ganhos


def outros_itens(alvo, verdade, erro_chute) -> dict:
    """Ganho de quem já soubesse o desconto dos outros itens do pregão. Antes do lance ninguém sabe: é só diagnóstico."""
    por = {}
    for n, i in enumerate(alvo):
        por.setdefault(i["id"], []).append(n)
    grupos = [g for g in por.values() if len(g) >= 3]
    erro = sum(abs(verdade[n] - np.median([verdade[k] for k in g if k != n])) for g in grupos for n in g)
    return {"itens": sum(map(len, grupos)), "ganho": 1 - erro / sum(erro_chute[g].sum() for g in grupos)}


def ler(*partes):
    lista = [i for p in partes for i in itens(p)]
    return lista, np.vstack([np.load(SAIDA / f"{p}.npy") for p in partes])


def main() -> None:
    parte = sys.argv[1]
    treino, vt = ler("treino") if parte == "ajuste" else ler("treino", "ajuste")
    alvo, va = ler(parte)
    y, verdade = np.array([i["desconto"] for i in treino]), np.array([i["desconto"] for i in alvo])
    print(f"treino {len(treino)} itens; {parte} {len(alvo)} itens de {len({i['id'] for i in alvo})} pregões")
    print("desconto, quartis:", np.quantile(verdade, [0.25, 0.5, 0.75]).round(3))
    if parte == "ajuste":
        ec = {n: np.abs(verdade - chute(treino, alvo, k)).mean() for n, k in CHUTES.items()}
        em = {
            m: np.abs(verdade - prever(*(lambda a, b: (a, y, b))(*variaveis(treino, vt, alvo, va, m)))).mean() for m in MODELOS
        }
        for n, e in (ec | em).items():
            print(f"  {n:24s} erro médio {100 * e:.2f} p.p.")
        ESCOLHA.write_text(json.dumps({"chute": min(ec, key=ec.get), "modelo": min(em, key=em.get)}, ensure_ascii=False) + "\n")
    escolha = json.loads(ESCOLHA.read_text())
    xt, xa = variaveis(treino, vt, alvo, va, escolha["modelo"])
    base, modelo = chute(treino, alvo, CHUTES[escolha["chute"]]), prever(xt, y, xa)
    ea, eb = np.abs(verdade - base), np.abs(verdade - modelo)
    c = comparar(alvo, ea, eb)
    baixo, alto = prever(xt, y, xa, "quantile", 0.1), prever(xt, y, xa, "quantile", 0.9)
    b0, b1 = np.quantile(y, [0.1, 0.9])
    resultado = {
        "parte": parte, **escolha, "itens": len(alvo), "quartis": np.quantile(verdade, [0.25, 0.5, 0.75]).tolist(),
        "pregoes": len({i["id"] for i in alvo}),
        "erro_chute": ea.mean(), "erro_modelo": eb.mean(), **c,
        "faixa80_modelo": {"cobre": ((verdade >= baixo) & (verdade <= alto)).mean(), "largura": (alto - baixo).mean()},
        "faixa80_chute": {"cobre": ((verdade >= b0) & (verdade <= b1)).mean(), "largura": b1 - b0},
        "aprovado": bool(c["ganho"] >= 0.1 and c["ic95"][0] > 0),
    }  # fmt: skip
    if parte == "ajuste":
        resultado |= {
            "erros": ec | em,
            "ganho_por_fatia_do_treino": curva(treino, vt, alvo, va, escolha["modelo"], verdade, ea),
            "sabendo_os_outros_itens": outros_itens(alvo, verdade, ea),
        }
    texto = json.dumps(resultado, ensure_ascii=False, indent=1, default=float)
    print(texto)
    (RESULTADOS / f"preco_{parte}.json").write_text(texto + "\n")


if __name__ == "__main__":
    main()
