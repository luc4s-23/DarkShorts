# DarkShorts Studio V0.7 — Aceleração de codificação

## Instalação

Feche a V0.6 com Ctrl+C depois de terminar as produções ativas.
Coloque o ZIP na pasta principal do DarkShorts (não dentro de outra pasta)
e execute no PowerShell 5.1:

```powershell
cd "D:\Softwares\Shorts\fortnite-dark-channel-mvp\DarkShorts"
Expand-Archive -LiteralPath .\darkshorts_v0_7.zip -DestinationPath . -Force
.\.venv\Scripts\python.exe .\test_dashboard_v07.py
if ($LASTEXITCODE -eq 0) {
    .\.venv\Scripts\python.exe .\dashboard_v0_7.py
}
```

O navegador abre http://127.0.0.1:8765. Não há nova dependência Python.
Mantenha a versão atual de FFmpeg/ffprobe, Pillow, os módulos de análise,
`creative_agent.py` e `voice_engine.py` (para narração).

O pacote cria somente novos scripts e este documento. Não move gravações,
não redefine o banco, não substitui os presets e não reprocessa vídeos antigos.
As tarefas pendentes antigas sem configuração de encoder usam Automático
ao serem iniciadas. Se necessário, feche a V0.7 e volte a iniciar a V0.6.
Não execute dois painéis ao mesmo tempo.

## Desempenho

No menu **Desempenho**, clique em **Testar encoders disponíveis** enquanto
nenhuma produção estiver ativa. O teste consulta os encoders incluídos
no FFmpeg, depois tenta codificar oito frames sintéticos H.264 horizontal
(1920 × 1080) e vertical (1080 × 1920). Um encoder listado pelo FFmpeg não é
necessariamente utilizável: depende também do hardware e dos drivers.

A escolha em Nova produção e no editor de revisão pode ser:

- Automático — tenta NVIDIA NVENC, AMD AMF, Intel Quick Sync, nessa ordem,
  e depois CPU.
- NVIDIA, AMD ou Intel — solicita aquele encoder; se indisponível ou se
  falhar durante a renderização, tenta CPU.
- CPU — utiliza libx264, sem tentar GPU.

A escolha é salva por tarefa na fila e no relatório. O log mostra o encoder
real, o motivo do fallback e o tempo em segundos. Cada etapa guarda o
resultado em `clips_manifest.json`, `edits_manifest.json` ou
`final_manifest.json`. No modo Gameplay, a composição final é uma cópia
da edição vertical já renderizada, sem codificar novamente.

A aceleração é aplicada à codificação H.264 dos clipes originais,
edições verticais, composição editorial/narrada e recortes de reedição.
A análise de gameplay, o OCR, os filtros de escala, zoom, blur e textos
continuam no fluxo anterior. Não há promessa de aceleração integral ou
de uma taxa específica. A saída continua MP4/H.264, áudio AAC quando
presente, 1080 × 1920 e 30 FPS no editor vertical. Os níveis de qualidade
dos encoders são aproximados; não garantem tamanho/qualidade idênticos.

Se o encoder de GPU falhar, removemos apenas seu arquivo temporário
incompleto antes de tentar CPU uma vez. Se a CPU também falhar, a execução
é registrada como falha. Cancelamentos não geram uma nova tentativa.
Nenhum driver será instalado pelo aplicativo.

## Teste local recomendado

1. Abra V0.7 e confira as produções, fila, galeria e presets anteriores.
2. Abra Desempenho e teste encoders disponíveis. Registre o recomendado.
3. Use uma gameplay já analisada (restaure-a em Armazenamento se necessário).
   Em Fonte, selecione a análise anterior: evita misturar o tempo de OCR
   com o teste de codificação. Produza 1 Short Editorial/híbrido com encoder
   Automático; confira se o log registra h264_nvenc ou o fallback correto.
4. Reproduza o Short e confira áudio, texto e zoom.
5. Repita com a MESMA análise, preset, quantidade de clipes, layout, modo e
   configuração de zoom, mas selecione CPU. Compare os tempos do encoder
   nos logs das três etapas. Os tempos dos oito frames do diagnóstico
   incluem inicialização e NÃO são um benchmark de produção.
6. Reedite um vídeo com opção Automático ou NVIDIA e confirme que a versão
   anterior e a nova continuam disponíveis.
7. Opcionalmente escolha um encoder marcado indisponível para conferir o
   fallback na máquina real. Não instale drivers nem desative dispositivos
   somente para provocar uma falha.
8. Reinicie o painel e confira a preferência registrada nas tarefas.
9. Teste o mesmo pacote no desktop quando possível; repita o diagnóstico.

Diagnóstico direto, opcional:

```powershell
.\.venv\Scripts\python.exe .\encoder_engine.py
```

## Validação realizada

31 testes automatizados aprovados, incluindo 22 regressões da V0.6,
seleção, fallback simulado durante render, cancelamento sem fallback,
proteção de arquivo preexistente, validação HTTP e preferência na fila.
Em ambiente Linux sem GPU utilizável, FFmpeg real selecionou CPU apesar
da presença de NVENC e Quick Sync na lista, e renderizou os três layouts,
o compositor editorial e o modo gameplay. Pipeline completo usando
manifesto de análise sintético e reedição também validados.
A codificação em GTX 1650, RTX 3060, AMD/Intel e a interface no navegador
Windows dependem de validação local. Não há benchmark real de GPU aqui.
