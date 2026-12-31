# Radar de Editais

[English](README.en.md)

Lê editais de pregão eletrônico publicados no [PNCP](https://pncp.gov.br), extrai os dados que decidem uma
participação (valor, prazo, processo, modo de disputa, registro de preços, exclusividade para ME/EPP) e recomenda
participar ou não. Cada resposta traz a citação e a página de onde saiu. Sem prova no texto, não há resposta.

O PNCP publica os mesmos fatos duas vezes: em campos estruturados e dentro do PDF. Este projeto usa os campos como
gabarito para medir a leitura do PDF, sem anotação manual.

## Resultados

208 registros do PNCP publicados de 1 a 10 de dezembro de 2026, 204 com texto legível, 43 mil trechos. Conjunto de teste,
sem ajustes feitos sobre ele. Máquina: 4 núcleos, sem GPU.

### Achar o trecho certo dentro do edital

686 perguntas sobre 134 editais, com mediana de 185 trechos cada. Acerto@5: a resposta está em um dos 5 trechos?

| Método | @1 | @5 (IC 95%) | @10 | Tempo |
|---|---|---|---|---|
| BM25 | 0,20 | 0,44 (0,40 a 0,47) | 0,58 | 8 ms |
| Densa (e5-small) | 0,23 | 0,49 (0,44 a 0,52) | 0,61 | 19 ms |
| Híbrida (BM25 + densa) | 0,25 | 0,51 (0,48 a 0,55) | 0,62 | 26 ms |
| BM25 + capa | 0,48 | 0,81 (0,77 a 0,84) | 0,89 | 10 ms |
| **BM25 + capa + forma da resposta** | **0,70** | **0,93 (0,91 a 0,95)** | **0,95** | 14 ms |
| Híbrida + capa + forma da resposta | 0,68 | 0,92 (0,90 a 0,94) | 0,96 | 35 ms |

O ganho veio de olhar os erros, não de um modelo maior. "Prazo de entrega da proposta" combina com dezenas de
cláusulas; a data está numa tabela curta da primeira página. Por isso as duas primeiras páginas entram na fusão como
uma lista a mais, e o trecho precisa conter um valor em reais, uma data ou um código, conforme a pergunta.

O reranker (bge-reranker-v2-m3) não compensou: em 60 perguntas do teste, acerto@5 de 0,85 contra 0,90 sem ele, e
2,3 s por pergunta em vez de 12 ms.

### Extrair os dados

Regra (expressões regulares) nos 139 editais do teste:

| Campo | Precisão | Cobertura |
|---|---|---|
| Valor total | 0,87 | 0,71 |
| Prazo | 0,93 | 0,88 |
| Processo | 0,84 | 0,77 |
| Modo de disputa | 0,91 | 0,85 |
| Registro de preços | 0,83 | 0,83 |

Duas correções vieram depois da primeira medição, e o teste foi medido uma vez para cada uma:

- **Prazo (29/12/2026):** a regra passou a ignorar datas até abril de 2021, como as de leis citadas. A precisão era 0,90:
  três respostas erradas deixaram de ser dadas.
- **Valor total (31/12/2026):** passou a pular limites de lei ("itens de até R$ 80.000,00") e parcelas ("valor máximo
  mensal"). A precisão era 0,84: os erros caíram de 13 para 10 em 115 editais, sem nenhum acerto a mais. São poucos casos,
  e a diferença pode ser acaso. Nos editais de ajuste o ganho parecia maior, com 3 acertos a mais.

Regra e LLM local (Qwen3.5 2B) nos mesmos 49 casos (valor, prazo e processo de 23 editais; IC 95%):

| Leitor | Precisão | Cobertura |
|---|---|---|
| Regra | 0,95 (0,82 a 0,99) | 0,81 (0,67 a 0,90) |
| LLM com verificador | 0,93 (0,78 a 0,98) | 0,63 (0,48 a 0,76) |
| Os dois juntos | 0,93 (0,81 a 0,97) | 0,88 (0,76 a 0,95) |

- **O modelo de 2B sozinho perde para a regra em cobertura.** Ele acrescenta 4 acertos que a regra não acha, a 20 s
  por campo. A diferença entre "juntos" e "regra" são 3 casos: indício, não prova.
- Quando os dois leem o mesmo valor, 23 de 24 estão certos. No caso restante o errado é o PNCP: o órgão digitou o
  número do pregão no campo do processo.
- Sem o dado no edital, o LLM se absteve nas 6 vezes. Nenhum valor foi inventado.
- Num edital os leitores discordaram do prazo porque o próprio edital se contradiz: 15/12 na capa, 15/10 na página 203.

Precisão: respostas certas sobre as dadas. Cobertura: respostas certas sobre os dados que o edital informa.

### Achar editais no acervo

135 perguntas; cada uma é a descrição de um item e a resposta é o edital que o compra. É um piso, porque outro edital
com o mesmo produto conta como erro.

| Sinais | @1 | @5 | @10 |
|---|---|---|---|
| Objeto da contratação | 0,39 | 0,54 | 0,59 |
| Trechos | 0,56 | 0,71 | 0,78 |
| Objeto + trechos (padrão) | 0,48 | 0,73 | 0,83 |

### Prever o preço vencedor (testado e descartado)

O Radar diz se vale participar, mas não a que preço. Testei prever o desconto do vencedor sobre o preço estimado, só com o que o
PNCP publica antes da disputa. O critério foi fixado antes da coleta: errar pelo menos 10% menos que o melhor chute simples.

| 1.967 itens de 601 pregões de setembro de 2026 | Erro médio no desconto |
|---|---|
| Chute: mediana do estado | 20,9 pontos |
| Modelo (LightGBM, com o texto do item) | 20,2 pontos |

O modelo erra 3,6% menos (IC 95%: 1,1% a 5,9%). **Reprovado, e por isso não entrou no produto.** A faixa que deveria conter o
preço real em 80% dos casos conteve em 67%.

- **Mais dados não resolvem.** Nos pregões de ajuste, o ganho foi de 3,8% com um quarto do treino e de 4,7% com ele inteiro.
- **O desconto é mais do pregão que do item.** Quem soubesse o desconto dos outros itens do mesmo pregão erraria 33% menos.
  Deve ser a concorrência do dia, que ninguém conhece antes do lance.
- Como referência, o vencedor ficou 20% abaixo do estimado, na mediana. A metade central foi de 2% a 43%.

## Como funciona

```
PNCP ──> PDFs ──> páginas ──> trechos ──> Postgres (BM25 + pgvector)
                                              │
        ┌─────────────── busca: BM25 + densa + capa, fundidas por RRF
        ▼
   extrator (LLM, um campo por vez) ──> verificador (código) ──> segundo leitor (regra) ──> decisor
        ▲                                     │
        └──── reprovado: volta com o motivo e mais trechos
```

| Etapa | Arquivo | Decisão que vale explicar |
|---|---|---|
| Coleta | `pncp.py` | Sorteia páginas da consulta com semente fixa. Abre ZIPs. Retoma de onde parou. |
| Páginas | `paginas.py` | Um trecho nunca cruza páginas, então a citação aponta a página exata. Versões substituídas do edital são descartadas: o órgão republica e deixa o antigo no mesmo registro, com o prazo velho. |
| Índice | `banco.py`, `schema.sql` | BM25 em SQL, porque `ts_rank` ignora a raridade dos termos. |
| Busca | `busca.py` | Dentro de um edital a busca vetorial é exata; HNSW só serve o acervo inteiro. |
| Agentes | `agentes.py` | O verificador é código: a citação tem de existir no trecho, conter o valor e trazer o rótulo dele. |
| Regras | `regras.py` | Expressões regulares são o segundo leitor. Só um dado lido igual pelos dois pode vetar uma licitação; os outros viram pendência, com a página para conferir. |
| LLM | `llm.py` | Mesma interface para um modelo aberto local e para o Claude. |

## Rodar

Precisa de [uv](https://docs.astral.sh/uv/) e Docker. O LLM padrão é local (Qwen3.5 2B, 1,3 GB) e não usa chave.

```bash
docker compose up -d --wait
uv run radar-editais coletar --alvo 200
uv run radar-editais indexar
uv run radar-editais buscar "central de atendimento telefônico"
uv run radar-editais analisar <id-do-edital> --ramo "operação de call center" --porte demais
uv run uvicorn radar_editais.api:app
```

Para usar o Claude, passe `--llm claude`:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

O pacote pré-compilado do llama.cpp usa só AVX2. Em CPU com AVX512 ou AMX, compilar para a máquina acelera a leitura:

```bash
CMAKE_ARGS="-DGGML_NATIVE=ON" uv pip install --reinstall-package llama-cpp-python --no-deps --no-sources \
  --index-url https://pypi.org/simple --no-binary llama-cpp-python "llama-cpp-python==0.3.38"
uv run --no-sync radar-editais analisar <id-do-edital>
```

## Avaliar

```bash
uv run python evals/gabarito.py
uv run python evals/busca.py --parte teste --metodos bm25 hibrida bm25+capa:tipo
uv run python evals/extracao.py --modelo regra --parte teste
uv run python evals/extracao.py --modelo local --parte teste --editais 24 --campos valor_total prazo_propostas processo
uv run python evals/acervo.py --parte teste
uv run python evals/preco/coletar.py teste 20260901 20260930 600   # os outros períodos estão no começo do arquivo
uv run python evals/preco/embutir.py treino ajuste teste
uv run --with lightgbm --with scikit-learn python evals/preco/medir.py teste
RADAR_BANCO_TESTE=postgresql://... uv run pytest
```

- 30% dos editais formam o conjunto `dev`, o único usado para ajustes. Os números deste arquivo são do conjunto `teste`,
  medidos uma vez; a exceção é o prazo lido pela regra, medido de novo depois de uma correção.
- O total do PNCP soma itens arredondados e difere um pouco do edital, então o valor aceita 0,5% de diferença.
- Quando PNCP e PDF discordam (prazo adiado sem trocar o arquivo, por exemplo), o caso sai da conta.

### Proteção contra piora

Todo pull request roda os testes unitários, com um Postgres vazio, e passa pelo [Portão de Qualidade](https://github.com/NebulozLTDA/portao-qualidade),
que compara a extração por regra com a da `main` em 288 casos dos 65 editais de ajuste e falha se ela piorou. Para rodar o
portão antes de enviar:

```bash
uvx --from git+https://github.com/NebulozLTDA/portao-qualidade portao rodar --base origin/main
```

- Enxerga quedas de 2,4 pontos ou mais; as menores costumam passar. Defeito que afeta um ou dois editais precisa de teste
  unitário: ler a data de uma lei como prazo, já corrigido, muda 1 dos 288 casos e não seria barrado.
- Só vigia a regra. Busca, LLM, leitura de PDF e corte em trechos continuam pedindo os comandos acima, rodados à mão.
- `evals/portao/editais.jsonl` tem trechos de editais publicados no PNCP: o começo de cada um e o texto em volta de datas,
  valores, números de processo e modo de disputa. CPF, RG, matrícula, e-mail e telefone foram mascarados. Nomes de
  servidores ficam como no documento oficial.
- O texto cortado dá o mesmo resultado do inteiro em 30 de 33 mudanças simuladas. As três que divergem leem os editais em
  outra quantidade ou ordem. Para esse tipo de mudança, use `evals/extracao.py`.

## Limites conhecidos

- `exclusivo_me_epp` não tem precisão medida, porque o PNCP marca "Sem benefício" em itens que o edital reserva a
  ME/EPP. Por isso o campo só gera pendência, nunca veto.
- A recomendação final não foi avaliada: não há gabarito de "a empresa deveria participar". Só a extração e a busca têm.
- A medição do preço só tem pregões com resultado publicado, disputados por menor preço e com orçamento aberto. Uma coleta nova
  traz outros pregões, porque o PNCP muda.
- A comparação com o LLM usa 49 casos. Para afirmar diferenças pequenas é preciso rodar mais editais.
- Falta OCR: 2 dos 208 registros são só imagem e ficam de fora. Outros 2 têm PDF que a biblioteca não abre.
- Uma análise completa leva perto de 2 minutos em 4 núcleos sem GPU.
- O caminho do Claude (`--llm claude`) tem teste unitário, mas nunca rodou contra a API real.
- Os editais são de dez dias de um mês. Outros períodos podem ter outra mistura de órgãos e modelos de documento.

## Licença

O código está sob a licença [MIT](LICENSE). Ela não cobre os textos dos editais em `evals/portao/editais.jsonl`, que são
documentos públicos do PNCP. Os modelos são baixados à parte e têm licenças próprias.
