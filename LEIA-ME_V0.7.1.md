# DarkShorts Studio V0.7.1 — Correção do recorte no editor

Atualização incremental para a V0.7 já instalada. Não substitui nem altera
os módulos de detecção, codificação, composição ou seus dados existentes.

## Instalar no PowerShell

Feche o painel V0.7 depois das operações em andamento. Coloque o ZIP na
pasta principal do projeto:

```powershell
cd "D:\Softwares\Shorts\fortnite-dark-channel-mvp\DarkShorts"
Expand-Archive -LiteralPath .\darkshorts_v0_7_1.zip -DestinationPath . -Force
.\.venv\Scripts\python.exe .\test_dashboard_v071.py
if ($LASTEXITCODE -eq 0) {
    .\.venv\Scripts\python.exe .\dashboard_v0_7_1.py
}
```

## O que mudou

- O editor usa a duração da faixa de vídeo do recorte disponível, medida
  pelo FFprobe, em vez de depender da duração arredondada do manifesto.
- "Manter a duração original (sem cortar)" começa marcado. Os campos de
  tempo ficam desabilitados: basta alterar o visual e renderizar. O
  recorte de origem é copiado sem recodificação antes da edição vertical.
- Desmarque a opção para editar o intervalo. Os campos aceitam segundos
  fracionários, sem exigir múltiplos de 0,1. O botão "Usar final do vídeo"
  restaura a duração exata. O resumo informa a duração resultante.
- O limite é a duração real do recorte. Um final ligeiramente arredondado
  para cima (até 0,5 s e correspondente ao arredondamento ao segundo ou
  a 1–3 casas decimais) é ajustado à duração real. Ex.: em 19,866667 s,
  19,9 ou 20 são aceitos. Valores fora desse limite continuam inválidos.
- Para recortar, o final deve ser maior que o início e a duração resultante
  deve ser de pelo menos um segundo. As mensagens explicam especificamente
  o que precisa ser ajustado e aparecem junto aos campos de tempo.
- O servidor valida novamente o intervalo. A versão anterior continua na
  galeria; a reedição sempre cria uma nova versão.

## Teste rápido

1. Abra V0.7.1 e reedite o Short que apresentou o erro.
2. Sem mudar o tempo, altere o gancho e renderize. Verifique a nova versão.
3. Abra a versão original, desmarque "Manter a duração original", inicie
   em 1 e clique em "Usar final do vídeo". Renderize.
4. Se a duração exata for próxima de 19,9 s, digite 20 no campo final e
   veja o ajuste automático. Teste também o valor 19,9.
5. Digite um final realmente maior que o vídeo e um intervalo inferior
   a um segundo: o motivo do bloqueio deve aparecer junto aos campos.
6. Marque novamente "Manter a duração original" e confira o reset dos
   campos. Confirme que nenhum vídeo anterior foi sobrescrito.

## Validação de desenvolvimento

37 testes Python passaram; os testes da lógica JS também passaram.
FFmpeg e FFprobe reais confirmaram recorte de 19,866667 s preservado
byte a byte e recorte de 1 s até o final com duração de 18,866667 s.
A interface completa em navegador não pôde ser validada neste ambiente
(o executável Chromium está ausente); a sintaxe JavaScript, a lógica
dos campos e a rota HTTP foram testadas separadamente. A validação
visual e regressão local no Windows permanecem sob os testes acima.
