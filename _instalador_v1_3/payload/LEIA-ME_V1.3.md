# DarkShorts Studio V1.3 — Editor de revisão

A V1.3 mantém o detector e os modos de qualidade da V1.2, filas, publicação
manual, exportações, Auto-clean, presets e aceleração de vídeo. A edição
trabalha sobre o recorte horizontal de origem associado ao Short selecionado.
Não modifica a gameplay nem a versão final anterior.

## Como usar

1. Na Galeria, clique em Reeditar. O player à esquerda reproduz o recorte
   original, sem exigir localização manual dos arquivos. A prévia vertical
   acima representa o layout e as escolhas editoriais com o frame atual.
   Expanda "Vídeo anterior" para comparar com o render anterior.
2. Na linha do tempo, arraste o controle de posição ou clique nos botões de
   eventos de OCR. São pistas de atordoamento/eliminação, não confirmação.
3. Por padrão, o recorte completo é preservado. Para cortar, desmarque
   "Manter a duração original", ajuste os sliders ou os campos numéricos.
   Também pode usar a posição atual como início ou final. Os sliders mantêm
   pelo menos um segundo de intervalo. O botão Restaurar duração volta ao
   recorte completo. Os segundos são relativos ao recorte, não à gameplay.
4. Clique em Reproduzir recorte. O player inicia no tempo escolhido e pausa
   no final selecionado. A prévia acompanha o vídeo.
5. No modo Editorial, informe o tempo do gancho: 0 a 15 segundos, contados
   a partir do início do novo recorte. Zero oculta o gancho. A identificação
   FORTNITE permanece. O valor padrão das produções anteriores é 3 segundos.
   Ver início do recorte permite observar o gancho.
6. A identidade de revisões anteriores é carregada quando o planejamento
   contém o estilo e os arquivos ainda estão disponíveis. Você continua
   podendo aplicar presets, trocar imagens, cores e fonte.
7. Confira as configurações e clique em Renderizar nova versão. Acompanhe
   Execução e atualize a Galeria ao concluir.

## Limites

- Esta prévia usa o vídeo real e simula os três layouts. Não pretende ser
  pixel a pixel idêntica ao FFmpeg/Pillow: zooms de evento, intensidade do
  blur, fonte e composição final podem variar. Os efeitos de zoom não mudaram.
- Se o navegador não carregar o MP4, os controles numéricos continuam
  disponíveis. Não é possível expandir o recorte para fora do arquivo
  horizontal associado; para recuperar uma parte anterior da gameplay,
  inicie uma produção a partir do original.
- O tempo de gancho vale para cada reedição editorial, não muda os presets
  nem o padrão de produção automática. Nenhuma conta ou API adicional é
  necessária.
- A V1.3 preserva os projetos e o histórico. Os manifestos antigos não são
  migrados nem reescritos.

## Checklist local

- [ ] Atualizar para V1.3 e rodar TESTAR_DARKSHORTS.bat.
- [ ] Conferir a galeria e os presets anteriores.
- [ ] Reeditar um Short e comparar recorte original e versão anterior.
- [ ] Buscar um evento de OCR e verificar a posição no player.
- [ ] Ajustar início e final (sliders e posição atual) e reproduzir recorte.
- [ ] Restaurar a duração original.
- [ ] Alternar central, blur e híbrido na prévia.
- [ ] Configurar um gancho com 5 segundos e conferir a duração renderizada.
- [ ] Configurar gancho com 0 segundos e conferir que o texto não aparece.
- [ ] Confirmar que as versões anteriores foram preservadas.
- [ ] Reiniciar o painel e conferir as configurações da nova versão ao reeditar.
