# DarkShorts V0.4.2.1 — correção de conexões SQLite

Substitua somente dashboard_v0_4_2.py e test_queue_v042.py na raiz DarkShorts.
O pipeline_v1_2.py original continua válido. Nenhuma alteração de esquema, dados, detector, presets ou renderização.

A versão anterior usava o gerenciador de contexto do SQLite, que conclui a transação mas não fecha a conexão. No Windows isso deixou os bancos de teste temporários bloqueados durante a limpeza. O hotfix fecha as conexões explicitamente, inclusive em exceções, e fecha a resposta HTTP de erro prevista no teste.

O painel mantém o nome do arquivo anterior; a interface indica V0.4.2.1.

Execute:
    .\.venv\Scripts\python.exe .\test_queue_v042.py

Resultado esperado: Ran 7 tests ... OK.
Se passar:
    .\.venv\Scripts\python.exe .\dashboard_v0_4_2.py

Os sete testes passaram no ambiente Linux/Python 3.12, incluindo o novo teste de fechamento efetivo e rollback. A validação no Windows/Python 3.15 ainda precisa ser realizada. Os testes usam somente bancos temporários, nunca workspace/reviews.sqlite3 do projeto real.
