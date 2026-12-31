"""Gera e guarda o embedding da descrição de cada item coletado. Uso: uv run python evals/preco/embutir.py treino ajuste"""

import sys

import numpy as np
from dados import SAIDA, itens

from radar_editais.modelos import embutir_trechos

for parte in sys.argv[1:]:
    vetores = np.array(list(embutir_trechos(i["descricao"][:300] for i in itens(parte))), dtype=np.float32)
    np.save(SAIDA / f"{parte}.npy", vetores)
    print(parte, vetores.shape)
