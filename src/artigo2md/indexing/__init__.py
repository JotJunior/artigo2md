"""Lógica pura da indexação de documentos (feature document-index): só biblioteca padrão, sem banco nem rede.

Usada pela API (`artigo2md.api`) e testável sem Docker. Nenhum caminho do conversor (`convert`, `serve`, `doctor`,
`worker`) importa este pacote, e ele nunca importa `torch`, `sentence_transformers`, `httpx` nem o driver do banco.
"""
