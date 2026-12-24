# DarkShorts Studio V0.6 — Armazenamento e correção do layout

## Instalação (Windows PowerShell 5.1)

Feche o painel V0.5 com Ctrl+C **depois** de terminar as produções ativas. Coloque
o ZIP na raiz de DarkShorts (junto de `darkshorts.py` e `.venv`). O ZIP contém
diretamente os cinco arquivos novos; não é necessário criar outra subpasta.

```powershell
cd "D:\Softwares\Shorts\fortnite-dark-channel-mvp\DarkShorts"
Expand-Archive -LiteralPath .\darkshorts_v0_6.zip -DestinationPath . -Force
.\.venv\Scripts\python.exe .\test_dashboard_v06.py
if ($LASTEXITCODE -eq 0) {
    .\.venv\Scripts\python.exe .\dashboard_v0_6.py
}
```

Painel: http://127.0.0.1:8765

Não substitua nem mova os módulos anteriores ainda. São necessários
`darkshorts.py`, o pacote `darkshorts/`, `clip_selector_v1_2.py`,
`creative_agent.py`, `auto_editor_v1_1.py` e `voice_engine.py`
(este último no modo narrado). A base de dados e os manifestos existentes
continuam no workspace. Para voltar à V0.5, feche o painel novo e execute o
anterior; os novos dados de inventário não são usados pela V0.5.

## Novidades

- Gancho híbrido: texto medido com a fonte real, quebra de linha automática,
  redução de tamanho quando necessário e imagem transparente limitada à
  borda superior de 1080 × 300 px. Presets, fontes e imagens continuam
  disponíveis. O tamanho selecionado é um máximo. Frases extremas podem ser
  abreviadas; a prévia do navegador é aproximada. Vídeos já renderizados
  não mudam: use Reeditar e renderize uma nova versão.
- Arquivamento automático: produção concluída; todos os Shorts existentes
  revisados (aprovados ou rejeitados); pelo menos um aprovado; todos os
  aprovados exportados; nenhuma tarefa pendente/ativa para a gravação.
  Ela deixa de aparecer no seletor de produção, mas o original continua
  guardado. Se uma aprovação/exportação mudar, o arquivamento automático
  pode ser revertido.
- Armazenamento: consulte as gravações ativas e arquivadas, espaço de disco,
  motivo do estado e arquivos temporários elegíveis. Arquive manualmente
  ou restaure. A restauração mantém a gravação ativa até clicar em
  "Voltar ao automático".
- Limpeza de segurança: desativada por padrão. Quando habilitada, verifica
  a cada cinco minutos enquanto o painel estiver aberto. Também há
  "Limpar elegíveis agora", com confirmação. Só elimina quadros e
  contact sheets declarados em manifestos e vídeos intermediários de edição
  já utilizados na composição final. Não elimina gameplays originais,
  recortes originais, Shorts finais, exportações, presets, histórico ou
  manifestos. Exige gravação arquivada, produção revisada/exportada,
  registro de pelo menos uma publicação por Short aprovado e 11 dias
  completos desde a última produção ou publicação. Bloqueia caminhos de
  origem divergentes (inclusive alguns de antes da troca do nome da pasta).
  Nenhuma limpeza ocorre durante produção ativa/exportação nem de uma
  gravação com produção pendente. O histórico registra arquivos e bytes.
- Publicação: as caixas de YouTube/TikTok/Instagram/Facebook continuam
  sendo apenas registros manuais. Marque apenas após a postagem real.
  A exportação em lote copia todos os selecionados para uma pasta: use
  "Abrir pasta". Downloads pelo navegador continuam individuais.

## Testes de aceitação

1. Abrir V0.6 e verificar fila, galeria, presets e exportações antigas.
2. Reeditar um Short híbrido com gancho comprido e fonte grande; conferir a
   prévia e o resultado final. A versão anterior deve permanecer.
3. Verificar Armazenamento e o seletor de produção. Uma gravação com Shorts
   pendentes não deve sumir automaticamente.
4. Revisar todos os Shorts de uma gravação e exportar todos os aprovados;
   atualizar Armazenamento e conferir se ela foi arquivada.
5. Restaurar uma gravação, verificar sua presença no seletor e retornar ao
   modo automático.
6. Reiniciar e conferir persistência. Confirmar que a limpeza automática
   vem desativada e que nenhum original foi removido.
7. Consultar o prazo e os motivos de bloqueio. Não é necessário esperar 11
   dias nem alterar as datas dos arquivos reais: o teste automatizado simula
   a passagem do prazo em diretórios descartáveis.
8. Se marcou redes só para teste, desmarque antes de habilitar o auto-clean.

Validação de desenvolvimento: 22 testes automatizados passaram em Linux
com Python, incluindo fila, exportações, arquivamento, limpeza e ajuste
do texto. Renderização de vídeo sintético via FFmpeg e inspeção visual da
borda aprovadas. A validação do painel no navegador e da integração com
o projeto real no Windows ainda depende dos testes locais.
