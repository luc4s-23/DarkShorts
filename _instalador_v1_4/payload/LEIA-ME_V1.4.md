# DarkShorts Studio V1.4 — Exportação e publicação assistida

Preserva o detector V1.2, o editor V1.3, a fila, os presets, as produções
anteriores e as configurações de armazenamento e encoder. Não exige novas
dependências nem serviços pagos.

## Texto de publicação

1. Na Galeria, em um Short ainda não exportado, clique em Texto de publicação.
2. Edite título (até 120 caracteres), descrição (até 2.000 caracteres) e
   hashtags (até 25, separadas por espaços; letras, números ou underline).
3. Salve. O texto fica persistido no SQLite, associado ao ID daquela versão.
   Restaurar texto automático remove apenas a personalização.
4. Ao exportar, o TXT e o manifesto JSON do lote usam esse texto; a legenda
   copiada no painel também. Não há nova renderização. O vídeo e o gancho
   gerado pelo editor permanecem inalterados.

O texto pode ser personalizado enquanto não houver uma exportação completa
da versão. Após exportar, o lote é preservado como registro imutável. Para
uma nova versão, use Reeditar e personalize o texto dela antes de exportar.
Os limites são do aplicativo, não garantem limites específicos das redes.

## Download de lote

- Selecione os Shorts aprovados ainda não exportados e use Exportar e
  baixar ZIP. O painel cria o lote normal e solicita um download no navegador.
  Se o navegador impedir o início automático, use Baixar lote em ZIP.
- Em Exportações e publicação, cada lote completo tem o botão Baixar lote em
  ZIP, inclusive lotes anteriores. O ZIP contém todos os MP4, TXT e o
  export_manifest.json associados ao lote. O filtro de publicação não exclui
  arquivos do pacote baixado.
- O ZIP é transmitido sob demanda, sem recompressão do vídeo, sem criar
  cópia ZIP permanente dentro do workspace. O download ainda ocupa espaço
  na pasta de downloads do navegador. Arquivos grandes usam ZIP64.
- Se algum arquivo esperado estiver ausente ou incompleto, o download do
  lote é recusado. Os demais downloads individuais continuam possíveis.
  Não mova ou altere os arquivos durante o download. Se a conexão falhar,
  baixe novamente. O servidor aceita um download ZIP por vez.

## Controle de publicação

Na área Exportações e publicação:
- Selecione uma rede para localizar os Shorts com ou sem postagem registrada
  naquela plataforma.
- Com Qualquer rede, "Com publicação registrada" significa pelo menos um
  registro entre as quatro redes; "Sem publicação registrada" significa
  nenhuma. Arquivos incompletos podem ser filtrados separadamente.
- Busque por títulos, descrições ou hashtags. Os indicadores contam os
  itens dos lotes de exportação (inclusive históricos).
- As caixas de seleção continuam sendo registros manuais; marcar não
  publica ou envia um vídeo, e baixar o ZIP não marca publicação.
- As regras atuais de arquivamento e Auto-clean permanecem inalteradas.

## Checklist local

- [ ] Atualizar e executar TESTAR_DARKSHORTS.bat.
- [ ] Conferir produções, presets, avaliações e exportações anteriores.
- [ ] Personalizar texto de um Short não exportado e salvar.
- [ ] Reiniciar o painel e conferir o texto personalizado.
- [ ] Restaurar o texto automático de outro Short.
- [ ] Selecionar dois Shorts aprovados e exportar/baixar ZIP.
- [ ] Abrir o ZIP e conferir os MP4s, TXTs, JSON e texto personalizado.
- [ ] Baixar um lote antigo em ZIP.
- [ ] Filtrar pendências de YouTube e de TikTok.
- [ ] Buscar um Short pelo título/hashtag.
- [ ] Registrar postagem manual e verificar o filtro.
- [ ] Conferir que não houve alteração dos vídeos nem dos lotes anteriores.

Não houve integração automática com APIs das redes. A validação de
postagens permanece manual, sem compartilhamento de credenciais.
