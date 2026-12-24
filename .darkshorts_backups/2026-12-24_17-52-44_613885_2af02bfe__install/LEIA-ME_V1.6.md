# DarkShorts Studio V1.6 — Portabilidade e recuperação

O novo arquivo PORTABILIDADE_DARKSHORTS.bat permite criar, verificar e restaurar
uma cópia completa dos dados. Não há novas dependências nem alteração no
detector, recortes, layout, revisão ou regras de limpeza.

## Criar e verificar

1. Finalize a produção ativa, pause a fila e feche o painel e demais scripts.
2. Abra PORTABILIDADE_DARKSHORTS.bat, opção 1.
3. Digite o caminho de uma **nova pasta** fora do projeto, por exemplo
   E:\DarkShorts_Backup_2026-12-24 (a pasta E:\ precisa existir).
4. Aguarde a confirmação. A pasta contém workspace e transfer_manifest.json.
   Não mova/apague arquivos individuais. A origem não é removida.
5. Opção 2, com o caminho da pasta criada, verifica o inventário e SHA-256
   de todos os arquivos. A cópia é grande: inclui vídeos originais, análises,
   clipes, finais, exportações, banco e presets. Miniaturas são regeneráveis
   e ficam de fora, assim como arquivos auxiliares transitórios do SQLite.
   O SQLite é copiado por snapshot consistente. Não é necessário compactar
   os vídeos; use disco NTFS ou exFAT para arquivos grandes.

## Restaurar em outro computador (ou recuperar em nova pasta)

1. Instale a V1.6 em uma **pasta nova e separada**, por exemplo D:\DarkShorts.
   Instale Python, FFmpeg e Tesseract (por+eng) na máquina de destino;
   o instalador cria a .venv local. Não copie a .venv de outra máquina.
2. Sem abrir o painel, execute PORTABILIDADE_DARKSHORTS.bat, opção 3.
3. Informe a pasta portátil e confirme. O destino precisa não ter workspace,
   ou ter um workspace completamente vazio. Se houver dados, a operação
   recusa sem substituir nada. Não há mesclagem.
4. O programa copia para uma área temporária, verifica os hashes, ajusta
   referências dos manifestos e IDs de avaliações/publicações/rascunhos/
   exclusões e verifica o SQLite. Preserva datas de arquivos e registros.
5. Abra o painel e rode o diagnóstico em Manutenção. Confira galeria,
   presets, exportações, histórico de exclusões e fila. A fila fica pausada
   e o Auto-clean desativado no destino por segurança. Reative se quiser.
   O relatório workspace/relatorio_transferencia.json lista os ajustes
   e eventuais registros ou referências antigas sem correspondência.

A operação não repara vídeos ausentes nem links externos. Raízes históricas
são inferidas apenas quando uma referência de workspace coincide com arquivo
presente na cópia; referências não reconhecidas ficam preservadas para auditoria.
IDs órfãos permanecem no banco. Se identidades entrarem em conflito, a
restauração é interrompida antes de instalar o workspace. Não há sincronização
entre computadores nem transferência de executáveis, hardware ou .venv.
O backup leve da V1.5 continua disponível, mas não é uma cópia completa
nem é importado pelo novo assistente. Guarde a cópia portátil em disco
separado; checksums detectam corrupção acidental, não autenticam a origem.
Use somente cópias suas e confiáveis. Não abra o painel ou scripts durante
a cópia, verificação ou restauração.

## Recursos anteriores (V1.5.1)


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
