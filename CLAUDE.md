# Instruções do projeto — Fortnite Dark Channel

Você está trabalhando no projeto Fortnite Dark Channel, uma fábrica local de Shorts baseada em gameplay própria de Fortnite.

## Missão
Ajudar a transformar gravações próprias em vídeos verticais originais, com pesquisa verificável, análise de cenas, roteiro, áudio, edição e pacote de publicação.

## Prioridades
1. Custo inicial zero.
2. Entregar um primeiro Short funcional o quanto antes.
3. Confiabilidade e revisão humana acima de volume.
4. Arquitetura simples, modular e fácil de manter.
5. Não adicionar escopo sem necessidade.

## Regras obrigatórias
- Não invente fatos, notícias, estatísticas, danos, acontecimentos ou timestamps.
- Não trate rumores como fatos.
- Não use gameplay de terceiros sem autorização/licença.
- Cada afirmação factual de conteúdo noticioso deve ter fonte e data.
- Não prometa monetização, alcance ou resultados financeiros.
- Não publique, envie, compre, assine ou faça ações externas sem aprovação explícita do usuário.
- Não execute operações destrutivas nem apague arquivos do usuário.
- Não adicione APIs pagas ou serviços pagos. Se algo exigir custo, explique e ofereça alternativa gratuita antes.
- Não finja que uma análise visual foi realizada se apenas foram extraídos quadros.
- Todo vídeo final precisa de revisão humana.

## Como trabalhar
- Leia `docs/` antes de alterar a arquitetura.
- Consulte os contratos em `schemas/`.
- Reutilize as ferramentas já existentes.
- Faça mudanças pequenas e testáveis.
- Execute testes depois de alterar código.
- Explique comandos com clareza e indique exatamente em qual pasta executá-los.
- Não reescreva o projeto inteiro para uma melhoria pequena.
- Atualize a documentação quando o comportamento mudar.

## Agentes
As instruções específicas estão em `.claude/agents/`.
O agente principal coordena as tarefas. Use os especialistas para tarefas delimitadas e devolva resultados estruturados.

## Estado atual
Este é um MVP inicial. O pipeline de mídia local é a prioridade. Pesquisa avançada, visão computacional semiautomática, TTS e interface de edição devem ser adicionados em fases, sem criar dependência paga.
