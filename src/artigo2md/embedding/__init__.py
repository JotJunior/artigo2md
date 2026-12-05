"""Worker de embeddings e reordenação do índice do acervo (feature `document-index`).

Este pacote é importado só pelo `artigo2md embed-worker` (extra `embeddings`). A API NUNCA importa torch nem
`sentence_transformers`; `contract.py` (a criar) é a única parte importável pela API e usa só a biblioteca padrão.
"""
