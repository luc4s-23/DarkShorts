# Atualização do detector para V2.1

## O que vem no pacote
- `darkshorts/media.py`: versão atualizada do detector.
- `tests/test_media_v21.py`: seis testes automatizados usando `unittest`, que já faz parte do Python.

## Aplicar no Windows (PowerShell)
Execute na raiz do projeto `fortnite-dark-channel` e ajuste apenas o nome do ZIP se necessário:

```powershell
Expand-Archive .\fortnite-dark-channel-v21-update.zip -DestinationPath .\_v21_update -Force
Copy-Item .\darkshorts\media.py .\backup_v2_20261208_153648\media.py.v2
Copy-Item .\_v21_update\v21_package\darkshorts\media.py .\darkshorts\media.py -Force
Copy-Item .\_v21_update\v21_package\tests . -Recurse -Force
```

O primeiro `Copy-Item` preserva a versão V2 no backup que você já criou. Só depois a versão nova substitui `darkshorts/media.py`.

## Testar
Ainda na raiz do projeto:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s .\tests -v
```

Esperado: seis testes aprovados (`OK`).

## Alterações da V2.1
- O OCR diferencia textos de nocaute/atordoamento e eliminação.
- Inclui um recorte OCR da região inferior central, além da kill feed e badge.
- Varre a janela investigada em passos de 0,5 segundo, em vez de apenas três instantes.
- O manifesto registra eventos OCR em uma linha temporal e correlaciona nocaute com eliminação posterior em até 12 segundos.
- A correlação é evidência para revisão humana, nunca confirmação automática.
- A extração detalhada usa 0,25 segundo também para possíveis nocautes.
- Se o Tesseract não estiver instalado, o detector continua executando sem OCR, como antes. Nesse cenário, não haverá identificação textual de nocaute/eliminação.

## Limitação deliberada
`possible_failed_engagement` fica disponível no esquema, mas não é atribuído automaticamente. A ausência de uma notificação de eliminação não prova que o confronto falhou. Sem evidência suficiente, o detector mantém `possible_combat` ou `unknown`.
