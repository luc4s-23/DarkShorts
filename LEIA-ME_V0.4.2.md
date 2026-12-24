# DarkShorts Studio — V0.4.2

Atualização de controle da fila. Não altera o OCR, o seletor de clipes, as regras de edição ou os presets.

## Instalação (Windows)

1. Feche o painel anterior **apenas quando não houver produção ou reedição em execução** (Ctrl+C no terminal).
2. Extraia os arquivos deste ZIP diretamente na pasta principal do projeto:
   `D:\Softwares\Shorts\fortnite-dark-channel-mvp\fortnite-dark-channel`
3. Preserve todos os módulos anteriores, a pasta workspace e reviews.sqlite3. Os novos arquivos têm nomes próprios.
4. No PowerShell, dentro da pasta principal, execute:

   ```powershell
   .\.venv\Scripts\python.exe .\test_queue_v042.py
   .\.venv\Scripts\python.exe .\dashboard_v0_4_2.py
   ```

O painel abre em http://127.0.0.1:8765. Os testes criam apenas uma pasta temporária; não usam suas gameplays nem modificam o workspace real.

## Controle da fila

- Pausar: impede o início da próxima produção automática; não pausa FFmpeg nem interfere na reedição manual.
- Retomar: libera o processamento.
- Priorizar: coloca uma tarefa pendente na primeira posição, sem interromper a atual.
- Cancelar: funciona antes do início ou durante a produção automática. No Windows, a tarefa usa um Job Object com encerramento em cascata; se a vinculação falhar, a execução não inicia.
- Tentar novamente: cria outra tarefa, com ID novo e as mesmas opções e referências de arquivos. Começa o pipeline novamente, não retoma um estágio intermediário. Caso a fonte tenha sido uma análise existente, reutiliza a mesma análise.
- Ver log: mostra o log atual ou histórico (últimos 30 mil caracteres).
- Reinício: mantém fila, avaliações e presets. Se houver interrupção sem conclusão registrada, a fila fica pausada até ser retomada.
- Cancelamento não remove arquivos. Recortes incompletos podem permanecer no disco. A limpeza automática está fora desta versão.

**Escopo:** os botões de cancelamento atuam na fila automática, não nas reedições manuais. Não encerre o computador ou o processo à força durante a edição. No Windows o Job Object protege os subprocessos das novas produções; o comportamento foi testado somente no ambiente Linux e deve ser confirmado no seu Windows.

## Checklist sugerido

- [ ] Testes unitários retornam OK.
- [ ] Painel inicia; produções, presets e avaliações anteriores permanecem.
- [ ] Pausar a fila; adicionar três produções (um clipe por produção para acelerar).
- [ ] Confirmar que nenhuma inicia enquanto a fila estiver pausada.
- [ ] Priorizar a terceira e cancelar a segunda.
- [ ] Retomar e confirmar que a terceira começa primeiro.
- [ ] Pausar enquanto ela está ativa e cancelar a terceira durante uma análise ou renderização.
- [ ] Confirmar que a terceira fica Cancelada; observar se seus processos FFmpeg/Tesseract param no Gerenciador de Tarefas.
- [ ] Confirmar que a primeira continua pendente, pois a fila está pausada.
- [ ] Tentar novamente a terceira; confirmar novo ID e registro original preservado.
- [ ] Retomar; aguardar a conclusão das tarefas restantes e conferir galeria e logs.
- [ ] Reiniciar quando o painel estiver ocioso; conferir persistência.

O teste de cancelamento usa um processo filho real simulado. O teste automatizado não valida a API Windows real no ambiente Linux; por isso, a confirmação local é necessária.
