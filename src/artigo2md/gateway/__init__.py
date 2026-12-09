"""Serviço de borda do gateway externo do chat (feature `chat-gateway`, fase 6).

Processo FINO: só fala HTTP. Não importa `artigo2md.store`, `artigo2md.llm`, `asyncpg`, embeddings nem conversão, e não
conhece o token do app nem a chave do LLM (FR-004, FR-005; dec-017). Só a API decide sobre tokens, escopo e custo; aqui
ficam as guardas de borda, a projeção por lista de permissão e a chamada à API com a credencial interna.
"""
