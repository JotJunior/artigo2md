"""Camada única de LLM do assistente (feature llm-providers).

Este pacote nunca é importado por `convert`, `serve`, `doctor` nem `worker`; só a API em container o usa. O
`__init__` não importa nada: os submódulos (e o `httpx`, usado só pelos adaptadores) são carregados sob demanda.
"""
