# Arquitetura do MVP

## Camadas
1. CLI: comandos do usuário.
2. Orquestração: estado das tarefas e passagem de artefatos.
3. Agentes: instruções editoriais especializadas.
4. Ferramentas: FFmpeg, ffprobe e scripts Python.
5. Workspace: vídeos, quadros, roteiros, áudio e saídas.

## Seis agentes
1. Líder/orquestrador: coordena, valida pré-requisitos e controla aprovações.
2. Radar: pesquisa e registra fatos com fontes, datas e validade.
3. Analista de gameplay: localiza cenas usando quadros e evidências.
4. Roteirista/diretor: cria uma narrativa fiel às fontes e à gameplay.
5. Produtor de áudio: gera narração e legendas com ferramentas gratuitas configuradas.
6. Editor/publicação: monta, revisa e prepara os metadados.

## Decisão de custo
O núcleo de processamento é local e gratuito. Claude Code pode exigir uma modalidade de acesso própria; o projeto não chama a API da Anthropic em runtime. Não presumir que o uso do Claude Code seja gratuito.

## Limite da visão computacional
A análise v2 em duas passagens automatiza a varredura (~2 FPS + áudio + sinais de kill feed/HUD), o OCR opcional via Tesseract e a extração investigativa adaptativa (0,25 s para combate/eliminação provável; menor frequência para demais casos), mas gera apenas categorias provisórias (`possible_elimination`, `possible_combat`, `movement_or_scene_change`, `unknown`). A confirmação semântica depende de revisão humana ou de um modelo de visão que esteja disponível sem custo. Não declarar análise automática completa nem confirmar eventos sem evidência.

## Próximas fases
- Fase 1: CLI, verificação de ambiente, scan, extração de quadros e renderização.
- Fase 2: radar com feeds/fontes configuráveis e registro de evidências.
- Fase 3: análise visual assistida e seleção de cenas.
- Fase 4: roteiro estruturado e aprovação.
- Fase 5: TTS local e legendas.
- Fase 6: editor visual leve e QA automatizado.
