"""Motor do assistente do acervo na API (feature chat-engine).

Só a API importa este pacote: `convert`, `serve`, `doctor` e `worker` nunca o carregam. Os módulos de lógica pura
(`verify`, `cost`) usam só a biblioteca padrão e os modelos do store; `artigo2md.llm` é usado só por `prompt`, `tools`
e `cycle`, que a API carrega sob demanda (`Services.chat`). O `__init__` não importa nada.
"""
