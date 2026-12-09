"""Plano de controle do gateway externo do chat na API (feature chat-gateway).

Lógica de tokens, custo, limites, registro de acesso e o serviço que as compõe. Só a API importa este pacote; ele
não importa o motor de conversão nem o do gateway (`artigo2md.gateway` é outro processo). Nenhum valor de token
aparece em mensagem, log nem registro: só o hash vai ao banco e só a resposta da emissão leva o valor.
"""
