# DarkShorts Studio V1.2 — Qualidade e cobertura do OCR

Esta versão mantém a interface, editor, fila, presets e armazenamento da V1.1.
O pipeline usa o detector 2.4 e seletor 1.4 quando a qualidade é Equilibrado
ou Rigoroso. O detector 2.4 é um módulo novo em darkshorts_studio; o detector
darkshorts/media.py existente permanece intacto. A opção Legado utiliza o
detector antigo e a seleção permissiva anterior.

## O que muda

- OCR 2 FPS nas janelas candidatas já encontradas pelo detector audiovisual.
- OCR complementar 1 FPS nos intervalos antes não investigados (lacunas
  de pelo menos 0,75 s), apenas na região de XP já calibrada.
- OCR em lotes de até 40 imagens, como na versão anterior.
- Eventos locais do HUD têm precedência: não é possível afirmar uma eliminação
  pessoal a partir de kill feed, áudio, mudança de cena ou assistência explícita.
- Leituras repetidas da mesma notificação são agrupadas; textos simultâneos
  podem registrar mais de um indício, sem identificar adversários.
- O novo seletor usa âncoras dos eventos e contexto limitado; evita grandes
  recortes de movimentação e separa acontecimentos distantes.
- Limite máximo de clipes é um teto, não meta obrigatória.
- Mantém auditoria nos clips_manifest.json, com accepted e selected por janela,
  evidence_level (hud_ocr ou audiovisual_only), quality_reason e combat_evidence
  em cada clipe. Os manifests antigos permanecem legíveis.
- O análise nova registra detector_version 2.4 e ocr.gap_scan; mantém as imagens
  de revisão e o OCR completo em ocr_partial.json.

## Qualidade no painel

Equilibrado (recomendado): prioriza OCR com leitura repetida ou confiança
mínima de 0,60 em leitura única (escala do OCR de 0 a 1), incluindo escudo
quebrado quando combate está habilitado. Aceita, excepcionalmente, atividade
audiovisual simultânea sustentada (não uma prova de combate).

Rigoroso: exige OCR repetido ou uma leitura única de confiança mínima 0,78.
Pode perder notificações breves/ruidosas. Não seleciona apenas audiovisual.

Legado: mantém o processo permissivo anterior, útil para comparar ou evitar
o tempo adicional de OCR complementar. Nenhum arquivo gerado será substituído.

As categorias são hipóteses para revisão. O detector não identifica o jogador
adversário, não garante encontrar todos os eventos, não diferencia automaticamente
Solo e Squad por metadados e não confirma que um knock e uma eliminação
próximos pertencem ao mesmo adversário. Em Solo, eliminações diretas são aceitas;
em Squad, knock sem eliminação continua knock. A busca complementar a 1 FPS
pode perder notificações curtas e aumenta o tempo de análise.
O HUD depende do posicionamento, idioma e escala validados nas gameplays.

## Testar

Use o instalador da distribuição V1.2. Depois, TESTAR_DARKSHORTS.bat e
INICIAR_DARKSHORTS.bat. Selecione a mesma gravação e análise anterior para
comparar o seletor (não executa novo OCR). Selecione Nova análise para usar
o detector 2.4, com OCR complementar. Faça o teste Solo e Squad.
O modo Legado usa o detector original em novas análises.

## Comparação offline com relatórios reais fornecidos anteriormente

Mesmas análises, OCR completo, qualidade balanced, incluir combate, máximo 10:
- Gravação de 899 s: V1.1 5 clipes / 202,5 s; V1.2 6 / 181,5 s.
- Gravação de 1936 s: V1.1 10 clipes / 286,0 s, 4 sem indicação de HUD
  no intervalo selecionado; V1.2 8 / 180,0 s, todos com indicação textual.
Esses números são do planejamento sobre relatórios, não avaliação visual
dos vídeos. Não foram medidas precisão/recall reais; compare os clipes no PC.

## Testes

65 testes automatizados do Studio (41 regressão + 24 novos) e 13 do instalador.
Pipeline real em Linux com vídeo sintético de 14 s, HUD inglês numa imagem
estática e sem áudio: zero candidatos audiovisuais, uma janela recuperada
no OCR complementar, um MP4 H.264 1080x1920. Os testes Windows/GPU/Tesseract
português e validação da precisão em vídeos reais ficam para aceitação.
