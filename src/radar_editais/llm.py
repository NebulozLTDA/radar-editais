"""LLM atrás de uma interface mínima: entra texto, sai um objeto Pydantic e o uso.

Dois provedores: um modelo aberto local (llama.cpp, sem chave) e o Claude. O resto do
sistema não sabe qual está em uso, então as avaliações comparam os dois com o mesmo código.
"""

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ValidationError

from . import config


class SemResposta(RuntimeError):
    """O modelo não devolveu um objeto utilizável."""


@dataclass
class Uso:
    entrada: int = 0
    saida: int = 0
    segundos: float = 0.0
    chamadas: int = 1

    def __add__(self, o: "Uso") -> "Uso":
        return Uso(self.entrada + o.entrada, self.saida + o.saida,
                   self.segundos + o.segundos, self.chamadas + o.chamadas)


class LLM(Protocol):
    nome: str

    def estruturar[T: BaseModel](self, sistema: str, pedido: str, esquema: type[T]) -> tuple[T, Uso]: ...


def _chatml(sistema: str, pedido: str) -> str:
    """Formato do Qwen com o raciocínio desligado (bloco <think> vazio).

    O texto do edital é de terceiros: tokens de controle nele encerrariam o turno do usuário.
    """
    limpo = re.sub(r"<\|.*?\|>|</?think>", " ", pedido)
    return (f"<|im_start|>system\n{sistema}<|im_end|>\n<|im_start|>user\n{limpo}<|im_end|>\n"
            "<|im_start|>assistant\n<think>\n\n</think>\n\n")


def _para_gramatica(esquema: dict) -> dict:
    """Tira os limites de tamanho do esquema.

    O conversor do llama.cpp aninha um nível por caractere permitido. Acima de 256 a gramática é
    rejeitada e o processo cai. O Pydantic continua conferindo o tamanho na resposta.
    """
    if isinstance(esquema, dict):
        fora = {"maxLength", "minLength", "maxItems"}
        # Dentro de "properties" as chaves são nomes de campos, não palavras do JSON Schema.
        return {k: {n: _para_gramatica(v) for n, v in x.items()} if k == "properties" else _para_gramatica(x)
                for k, x in esquema.items() if k not in fora}
    return [_para_gramatica(x) for x in esquema] if isinstance(esquema, list) else esquema


class Local:
    """GGUF via llama.cpp. A gramática derivada do esquema garante JSON válido."""

    def __init__(self, repo: str = "unsloth/Qwen3.5-2B-GGUF", arquivo: str = "Qwen3.5-2B-Q4_K_M.gguf",
                 threads: int | None = None) -> None:
        from huggingface_hub import hf_hub_download
        from llama_cpp import Llama

        pasta = config.MODELOS / repo.split("/")[1]
        caminho = pasta / arquivo
        if not caminho.exists():
            hf_hub_download(repo, arquivo, local_dir=pasta)
        self.nome = arquivo.removesuffix(".gguf")
        self._llm = Llama(str(caminho), n_ctx=8192, n_threads=threads or os.cpu_count(), verbose=False)
        self._trava = threading.Lock()  # um contexto do llama.cpp atende uma chamada por vez

    def estruturar[T: BaseModel](self, sistema: str, pedido: str, esquema: type[T]) -> tuple[T, Uso]:
        from llama_cpp import LlamaGrammar

        gramatica = LlamaGrammar.from_json_schema(json.dumps(_para_gramatica(esquema.model_json_schema())), verbose=False)
        with self._trava:
            t = time.perf_counter()
            r = self._llm.create_completion(
                _chatml(sistema, pedido), grammar=gramatica, temperature=0, max_tokens=400)
            s = time.perf_counter() - t
        uso = Uso(r["usage"]["prompt_tokens"], r["usage"]["completion_tokens"], s)
        try:
            return esquema.model_validate_json(r["choices"][0]["text"]), uso
        except ValidationError as e:  # saída cortada em max_tokens
            raise SemResposta(str(e)[:200]) from e


class Claude:
    """Claude pela API da Anthropic. Usa ANTHROPIC_API_KEY ou o login do CLI `ant`."""

    def __init__(self, modelo: str = "claude-opus-5-6", esforco: str = "low", cliente=None) -> None:
        import anthropic

        self.nome = modelo
        self._esforco = esforco
        self._cliente = cliente or anthropic.Anthropic()

    def estruturar[T: BaseModel](self, sistema: str, pedido: str, esquema: type[T]) -> tuple[T, Uso]:
        t = time.perf_counter()
        try:
            r = self._cliente.beta.messages.parse(
                model=self.nome, max_tokens=8000, system=sistema,
                messages=[{"role": "user", "content": pedido}],
                output_format=esquema, output_config={"effort": self._esforco},
                # Se um classificador recusar o pedido, a API repete em outro modelo.
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            )
        except ValidationError as e:
            raise SemResposta(str(e)[:200]) from e
        if r.stop_reason != "end_turn" or r.parsed_output is None:
            raise SemResposta(f"stop_reason={r.stop_reason}")
        return r.parsed_output, Uso(r.usage.input_tokens, r.usage.output_tokens, time.perf_counter() - t)


def criar(nome: str | None = None) -> LLM:
    """`local` (padrão), `local-4b` ou `claude`. Também lê RADAR_LLM."""
    nome = nome or os.getenv("RADAR_LLM", "local")
    if nome == "local":
        return Local()
    if nome == "local-4b":
        return Local("unsloth/Qwen3.5-4B-GGUF", "Qwen3.5-4B-Q4_K_M.gguf")
    if nome == "claude":
        return Claude()
    raise ValueError(f"LLM desconhecido: {nome}")
