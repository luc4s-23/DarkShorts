# DarkShorts Studio V1.5.1 — Navegação, miniaturas e exclusão manual

A V1.5.1 consolida os recursos validados na V1.5. Não há mudanças no detector,
no recorte, na renderização, nos presets ou nas regras do Auto-clean. Continua
local, sem novas dependências e sem integração de publicação automática.

## Navegação

- Tabelas de fila, histórico, armazenamento, hardware, manutenção e
  exclusões têm altura máxima, rolagem interna e cabeçalhos fixos.
- A galeria exibe até 12 Shorts por página, com navegação Anterior/Próxima.
  A seleção para exportar permanece entre páginas e filtros.
- Os lotes de exportações têm rolagem interna. Os registros não são apagados.

## Miniaturas

O player da galeria usa um JPEG do próprio Short, solicitado quando se
aproxima da área visível. O FFmpeg lê um quadro do vídeo final, de preferência
a 1 segundo; usa o início como alternativa. Não precodifica todo o MP4.
As imagens são armazenadas em workspace/thumbnails e identificadas pelo
vídeo, tamanho e data de modificação. O player continua com preload=none,
sem reprodução automática; o vídeo só é carregado ao tocar. A duração
pode aparecer como 0:00 antes da reprodução. O editor de revisão também
carrega a miniatura da versão final anterior. Se o FFmpeg não conseguir
ler o arquivo, o player pode permanecer preto; tente reproduzir ou
atualizar a galeria. As miniaturas são descartáveis.

## Excluir Short

Na galeria, clique em Excluir Short e confirme. Funciona com vídeos
pendentes, aprovados ou rejeitados. A exclusão é permanente, sem lixeira,
e remove apenas o MP4 final da versão escolhida e sua miniatura.
Não apaga gameplays, clips de origem, versões irmãs, arquivos intermediários,
exports/ZIPs, manifestos, avaliações, fila ou registros de publicação.
Não há exclusão em massa nem exclusão de lotes nesta versão.

O histórico de Shorts excluídos continua acessível abaixo da galeria, com
data, avaliação anterior, produção e tamanho. Ele também integra o backup
leve do banco. A manutenção distingue exclusão manual de arquivo faltante.
Se uma cópia for restaurada no mesmo caminho, volta a aparecer na galeria.
A operação só é permitida quando não houver produção/revisão ou exportação
ativa; se o Windows bloquear o arquivo, feche o player e tente novamente.
A exclusão não altera a política do Auto-clean: continua exigindo os
critérios anteriores para arquivar e limpar intermediários. Uma versão
excluída não é pendente de revisão; uma versão aprovada e já exportada
continua contando para o histórico de exportações.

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
- [ ] Rolar fila e histórico por dentro das tabelas; cabeçalho deve ficar visível.
- [ ] Navegar pela galeria com Anterior/Próxima e filtrar por avaliação.
- [ ] Conferir miniaturas e reproduzir um vídeo.
- [ ] Rolar exportações e baixar um lote anterior.
- [ ] Escolher um Short descartável, cancelar a confirmação e conferir que continua.
- [ ] Excluir o mesmo Short, confirmando, e conferir o histórico de excluídos.
- [ ] Verificar que a manutenção não acusa o Short excluído como arquivo perdido.
- [ ] Reiniciar e verificar que a exclusão, histórico e avaliações persistem.
- [ ] Conferir que os originais, demais versões e exportações permanecem.

A verificação é sob demanda; não há novo auto-clean ou exclusão automática.
