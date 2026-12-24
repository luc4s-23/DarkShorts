# DarkShorts Studio V1.0 — Consolidação do MVP

Atualização para uma instalação V0.7.1 já funcional. Não é um instalador
autônomo para um computador novo. Não instala programas, drivers ou serviços,
nem precisa de uma conta externa para os modos Gameplay e Editorial.

## Instalar no Windows

1. Deixe terminar as produções e feche o painel anterior com Ctrl+C.
2. Coloque o ZIP na pasta principal do DarkShorts, ao lado da pasta .venv.
3. No PowerShell 5.1, nessa pasta:

```powershell
cd "D:\Softwares\Shorts\fortnite-dark-channel-mvp\DarkShorts"
Expand-Archive -LiteralPath .\darkshorts_v1_0.zip -DestinationPath . -Force
.\TESTAR_DARKSHORTS.bat
```

O teste verifica dependências e roda testes automatizados em pastas temporárias.
O diagnóstico não instala nada e não precisa carregar uma gameplay.
Se tudo estiver OK, clique duas vezes em INICIAR_DARKSHORTS.bat no Explorer
ou execute:

```powershell
.\INICIAR_DARKSHORTS.bat
```

O painel usa http://127.0.0.1:8765. A janela do terminal é o servidor local:
mantenha-a aberta enquanto utiliza o sistema. Aguarde as produções terminarem
antes de fechá-la. Não execute o painel anterior ao mesmo tempo.

## Estrutura e compatibilidade

```text
DarkShorts/
  INICIAR_DARKSHORTS.bat
  TESTAR_DARKSHORTS.bat
  LEIA-ME_V1.0.md
  darkshorts_studio/
    __main__.py           # entrada única
    dashboard.py         # painel, fila, revisão, exportação e armazenamento
    pipeline.py          # produção
    clip_selector.py     # seleção e corte
    editor.py            # edição vertical
    creative.py          # título, gancho e metadados
    composer.py          # composição final
    encoder.py           # aceleração e fallback
    doctor.py            # diagnóstico
    paths.py             # caminhos relativos à instalação
    web/
      index.html
      styles.css
      app.js
  tests_studio/          # testes isolados da instalação real
  darkshorts/media.py    # detector já instalado, NÃO fornecido/substituído
  voice_engine.py        # existente, opcional para narração
  .venv/                 # existente
  workspace/             # dados existentes
```

A interface e os formatos de relatórios são os da V0.7.1.
A versão 1.0 identifica o Studio; os submódulos mantêm suas próprias versões
nos nomes históricos e nos manifests. As novas produções incluem studio_version
nos relatórios do pipeline e da revisão. Os scripts antigos não são chamados
pelo pacote novo, com exceção do detector e da narração indicados acima.
Não é necessário mover ou apagar scripts antigos nesta atualização.

A atualização não contém o workspace, não reconstrói o SQLite e não move
gameplays, presets, exportações ou revisões. O comportamento do auto-clean
continua conforme suas configurações existentes. Antes de qualquer mudança de
computador ou de pasta, lembre que alguns manifests anteriores armazenam
caminhos absolutos; o pacote não migra mídias antigas automaticamente.

## Comandos úteis

```powershell
.\.venv\Scripts\python.exe -m darkshorts_studio --doctor
.\.venv\Scripts\python.exe -m unittest discover -s tests_studio -v
.\.venv\Scripts\python.exe -m darkshorts_studio --no-browser
```

O diagnóstico exige FFmpeg, ffprobe, Pillow e o detector existente; o Tesseract
é recomendado para reconhecer eventos. Narração permanece opcional e depende
das ferramentas e dos serviços que já eram utilizados pelo seu voice_engine.py.
O diagnóstico não mede desempenho de GPU: use Desempenho no painel.

## Validação de aceitação

- [ ] Diagnóstico e testes automáticos terminam sem falha.
- [ ] Iniciar pelo atalho e conferir o título V1.0.
- [ ] Conferir galeria, presets, histórico de fila e exportações anteriores.
- [ ] Importar uma gameplay inédita e produzir dois Shorts com preset e encoder Automático.
- [ ] Reeditar um deles (manter duração e depois iniciar em 1 segundo).
- [ ] Conferir reprodução, texto dentro da borda e preservação das versões.
- [ ] Aprovar e exportar um Short.
- [ ] Fechar/reabrir e conferir persistência.
- [ ] Conferir Armazenamento, sem modificar a configuração de limpeza por acidente.

## Validação realizada na entrega

41 testes automatizados aprovados em ambiente Linux isolado, incluindo os 37
testes de regressão anteriores, diagnóstico de dependências e integridade da
estrutura. JavaScript verificado com Node. Produção real por CPU a partir de
manifesto sintético gerou MP4 H.264 1080x1920 com áudio AAC; verificação via
ffprobe. Inicialização HTTP local e bloqueio da segunda instância testados.
A instalação Windows, GPU NVIDIA física e integração com o detector/narrador
existentes ainda precisam da validação na máquina do usuário.

## Voltar para V0.7.1

Feche a versão nova e, na pasta principal, execute a versão anterior que já
possuía. Não execute ambas juntas. Não restaure/apague o banco ou a mídia:
os esquemas de dados e formatos de relatório continuam compatíveis.
