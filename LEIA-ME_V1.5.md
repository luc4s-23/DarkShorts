# DarkShorts Studio V1.5 — Saúde e manutenção

A V1.5 consolida os recursos validados na V1.4. Não há mudanças no detector,
no recorte, na renderização, nos presets ou nas regras do Auto-clean. Continua
local, sem novas dependências e sem integração de publicação automática.

## Manutenção

Abra Manutenção no menu lateral e clique em Verificar agora.

- Diagnóstico do SQLite faz uma leitura com PRAGMA quick_check. É uma
  verificação básica, não uma auditoria integral de todos os registros.
- Exibe Python, sistema, núcleos lógicos e disponibilidade das dependências.
  O teste de encoders continua na seção Desempenho.
- Mostra espaço livre no volume do workspace e tamanhos lógicos dos arquivos
  por categoria. Avisa quando o espaço livre estiver abaixo de 10 GiB ou 10%,
  e indica situação crítica abaixo de 2 GiB. Não bloqueia nem apaga arquivos.
  Links simbólicos e junctions são ignorados; relatórios indicam erros de leitura.
- Inspeciona manifests de produções e exportações, presença e tamanho de
  arquivos duráveis. Não decodifica os vídeos nem verifica sua qualidade.
  Uma ocorrência pode ter sido causada por mudança manual de caminho ou
  remoção externa. Caches intermediários não são avaliados.
- Nenhum reparo automático é aplicado. Para medir com menos variações,
  prefira fazer a verificação quando a fila estiver ociosa.

## Tempos do processamento

Novas produções registram tempo total e duração de cada etapa efetivamente
executada (análise, recorte, criação, edição, narração e composição, conforme
o modo escolhido). Uma nova revisão registra o tempo total. A hora de espera
na fila não faz parte da duração. Trabalhos interrompidos abruptamente podem
não registrar o tempo final. As versões anteriores não recebem tempos
retroativos; são contadas como sem medição. A tela exibe até 20 execuções
recentes com medição disponível.

## Backup de configurações

Clique em Baixar backup de configurações. O navegador recebe um ZIP contendo:

- reviews.sqlite3: cópia consistente do banco via API de backup do SQLite,
  com avaliações, fila, presets, registros de publicação e configurações.
- visual_assets/: imagens e fontes importadas nos formatos suportados.
- backup_manifest.json: versão, data, tamanho e SHA-256 dos arquivos.

A cópia não inclui gameplays, Shorts, lotes exportados, manifests externos,
venv ou executáveis. Assim, não equivale a um backup integral do projeto,
nem permite migrar automaticamente dados para outro computador. Os arquivos
originais permanecem intactos. Guarde o ZIP fora do workspace; idealmente
em outro disco. Para preservar também os vídeos e relatórios, faça um backup
separado do projeto e do workspace.

A geração do ZIP usa espaço temporário no volume do sistema, e a pasta de
downloads precisa comportar o arquivo. Faça o backup com a fila ociosa,
sem editar presets durante a operação. O banco copiado e os hashes são
verificados antes do download. Não há restauração automática pela interface
nesta versão; a restauração de código do instalador é uma função diferente.

## Checklist local

- [ ] Atualizar e executar TESTAR_DARKSHORTS.bat.
- [ ] Conferir os projetos, presets, fila e exportações anteriores.
- [ ] Abrir Manutenção e executar a verificação.
- [ ] Conferir espaço livre, categorias de armazenamento e ocorrências.
- [ ] Verificar que produções antigas aparecem sem medição, sem tempos inventados.
- [ ] Produzir um Short e verificar o tempo total e de cada etapa.
- [ ] Reeditar um Short e conferir o tempo total da revisão.
- [ ] Baixar backup de configurações e abrir o ZIP.
- [ ] Conferir o banco, manifesto e recursos visuais existentes, sem MP4.
- [ ] Baixar um lote antigo e confirmar que arquivos anteriores foram preservados.

A verificação é sob demanda; não há novo auto-clean ou exclusão automática.
