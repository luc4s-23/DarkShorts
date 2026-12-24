# DarkShorts Studio V0.5 — exportações e registro manual de postagem

## Instalar

Feche o painel anterior quando a fila e as reedições estiverem ociosas. Copie os arquivos deste pacote diretamente para a raiz DarkShorts (a mesma pasta de pipeline_v1_2.py e .venv). Os arquivos são novos; as versões anteriores não são substituídas.

No PowerShell, na raiz do projeto:

    .\.venv\Scripts\python.exe .\test_dashboard_v05.py
    if ($LASTEXITCODE -eq 0) {
        .\.venv\Scripts\python.exe .\dashboard_v0_5.py
    }

O painel continua em http://127.0.0.1:8765, sem dependências novas. Mantenha pipeline_v1_2.py e todos os demais módulos atuais. Nenhuma reanálise ou renderização é necessária para exportar Shorts que já existem na galeria.

## Usar

1. Na Galeria e revisão, aprove os vídeos desejados. Filtre por Aprovados não exportados.
2. Marque os vídeos individualmente ou use Selecionar aprovados (até 100). Há também um botão Exportar este Short por vídeo aprovado.
3. Clique em Exportar selecionados. Aguarde a conclusão da cópia. Um lote completo é registrado em Exportações.
4. Abra a pasta pelo botão Abrir pasta (Windows) ou baixe individualmente o MP4, o texto e o manifesto pelo navegador.
5. Copiar legenda copia título, descrição e hashtags existentes. Se o manifesto criativo antigo não estiver disponível, o título da galeria será usado, sem inventar descrição ou hashtags.
6. Depois de postar por conta própria, marque as redes correspondentes (YouTube, TikTok, Instagram e/ou Facebook). Desmarque para corrigir um registro. Marcar não publica conteúdo nem verifica a postagem.

## Arquivos

    workspace/
      exports/
        AAAA-MM-DD_HH-MM-SS_micros__shorts_id/
          001_titulo_id.mp4
          001_titulo_id.txt
          002_outro-titulo_id.mp4
          002_outro-titulo_id.txt
          export_manifest.json

Cada lote tem um nome único, o manifesto identifica o vídeo e a produção de origem, e o texto é salvo em UTF-8 com BOM para compatibilidade com Windows. O vídeo exportado é uma cópia byte a byte; não é recodificado. Os originais continuam intactos. Isso usa espaço adicional no disco. O sistema impede duplicar exportações disponíveis; se o arquivo exportado for removido, pode ser exportado novamente, sem apagar o manifesto anterior. Uma mudança de aprovação durante a cópia invalida a operação inteira.

A nova tabela publications em reviews.sqlite3 é criada automaticamente e mantém datas de registro por vídeo e plataforma. Presets, avaliações, fila e produções anteriores não são modificados. Para uma migração de pasta do projeto, os manifestos antigos ainda precisam apontar para arquivos existentes (mesma limitação das versões anteriores).

A limpeza automática e publicação via API das redes **não** fazem parte desta versão. Se o processo for encerrado à força durante uma cópia, uma pasta .partial pode permanecer, mas não é exibida como lote válido.

## Testes

- 7 testes de regressão da fila, incluindo cancelamento de subprocessos e fechamento do SQLite.
- 7 testes novos de exportação e publicação, incluindo cópia, bloqueio de não aprovados e duplicidades, recuperação após exclusão de uma cópia, falha sem lote parcial, persistência e rotas de download.

Passaram 14/14 no Linux/Python 3.12. O JavaScript foi validado com Node. O navegador Chromium local não iniciou; portanto, a interação visual, abertura de pasta e clipboard no Windows precisam ser validados na máquina do usuário. Os testes usam bancos e arquivos temporários, não a pasta workspace real.
