# Fluxo de produção

1. `/short`: criar uma produção e verificar gravações.
2. Radar e Analista trabalham em paralelo quando possível.
3. Líder apresenta ideias e evidências.
4. Usuário escolhe a pauta.
5. Roteirista produz roteiro associado a cenas e fontes.
6. Usuário aprova o roteiro.
7. Produtor de áudio gera voz/legendas, se configurado.
8. Editor monta o vídeo com plano JSON.
9. Editor verifica arquivo e relatório técnico.
10. Usuário assiste e aprova.
11. Publicação manual pelo usuário.

## Estados sugeridos
NEW -> RESEARCHING -> ANALYZING -> IDEAS_READY -> TOPIC_APPROVED -> SCRIPT_READY -> SCRIPT_APPROVED -> ASSETS_READY -> RENDERED -> QA_PENDING -> APPROVED

Qualquer falha deve gerar estado FAILED com mensagem clara. Uma rejeição deve voltar à etapa editável sem apagar versões anteriores.
