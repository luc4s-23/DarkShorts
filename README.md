# Fortnite Dark Channel — MVP gratuito

Fábrica local para transformar gameplays próprias de Fortnite em Shorts verticais.
O MVP prioriza velocidade, custo zero e revisão humana. Não depende de APIs pagas.

## O que já faz
- Verifica se Python e FFmpeg/ffprobe estão disponíveis.
- Localiza gravações em `workspace/input/gameplays`.
- Faz análise de gameplay v2 em duas passagens (~2 FPS com imagens reduzidas + variação de volume do áudio + regiões de kill feed/badge na passagem 1; investigação adaptativa de 0,25 s para combate/eliminação provável e frequência menor para demais casos na passagem 2).
- Usa Tesseract OCR local de forma opcional nas regiões de kill feed e badge de eliminação (continua normalmente caso o Tesseract não esteja instalado).
- Classifica candidatos apenas em categorias provisórias (`possible_elimination`, `possible_combat`, `movement_or_scene_change`, `unknown`) com confiança e evidências datadas.
- Gera folhas de contato (contact sheets) por candidato (se Pillow estiver instalado) e relatório JSON sem confirmar eventos automaticamente.
- Preserva análises anteriores criando uma nova pasta `run_*` a cada execução.
- Usa um plano de edição JSON para cortar e montar um vídeo vertical 9:16.
- Mantém os agentes, prompts, regras e contratos de dados em arquivos separados.
- Registra o estado de cada produção.

## Limites honestos da primeira versão
- A análise automática v2 apenas aponta hipóteses provisórias (`possible_elimination`, `possible_combat`, `movement_or_scene_change`, `unknown`) por mudança visual, áudio e OCR opcional; ela não confirma eliminações, vitórias ou acontecimentos do jogo. Toda interpretação exige revisão humana (ou modelo de visão disponível).
- O radar começa com fontes configuráveis e registro de links; não promete detectar tendências sozinho.
- Narração local depende da instalação de um motor TTS e de uma voz compatível. O projeto não baixa vozes automaticamente.
- Publicação no YouTube é manual. Nenhum agente publica sem aprovação.
- O resultado precisa ser assistido antes de postar.

## Requisitos
- Python 3.10 ou superior.
- FFmpeg e ffprobe instalados e disponíveis no PATH.
- Windows 11, Linux e macOS são suportados em princípio.

Opcional:
- Pillow para gerar a folha de contato: `python -m pip install -r requirements.txt`.
- Tesseract OCR no PATH (opcional) para extração local de texto da kill feed.

## Começar (Windows PowerShell)
```powershell
cd caminho\para\fortnite-dark-channel
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
py darkshorts.py doctor
py darkshorts.py scan
```

Se o PowerShell bloquear a ativação, use diretamente:
```powershell
.\.venv\Scripts\python.exe darkshorts.py doctor
```

## Começar (Linux/macOS)
```bash
cd fortnite-dark-channel
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python darkshorts.py doctor
python darkshorts.py scan
```

## Primeiro teste
1. Coloque um vídeo seu em `workspace/input/gameplays/`.
2. Execute `python darkshorts.py scan`.
3. Execute `python darkshorts.py analyze --video "NOME_DO_VIDEO.mp4"`.
4. Abra a pasta `run_*` criada em `workspace/analysis/<NOME_DO_VIDEO>/`, confira `analysis_manifest.json` e os `contact_sheet.jpg` dentro de `candidates/`.
5. Copie `examples/edit_plan.example.json` para `workspace/editing/edit_plan.json`.
6. Ajuste `source` e os tempos dos segmentos conforme os quadros reais.
7. Execute `python darkshorts.py render --plan workspace/editing/edit_plan.json`.
8. Assista ao arquivo em `workspace/output/` e revise antes de publicar.

## Comandos
```bash
python darkshorts.py doctor
python darkshorts.py scan
python darkshorts.py analyze --video "partida.mp4"
python darkshorts.py analyze --video "partida.mp4" --interval 0.5 --detail-interval 0.25 --low-detail-interval 1.0 --pad 3
python darkshorts.py render --plan workspace/editing/edit_plan.json
python darkshorts.py status
```

## Estrutura
- `.claude/agents/`: instruções dos seis agentes para Claude Code.
- `docs/`: especificação, arquitetura, fluxo e política editorial.
- `schemas/`: contratos JSON entre etapas.
- `config/`: configurações locais.
- `workspace/`: arquivos de trabalho e resultados.
- `darkshorts.py`: CLI local.
- `darkshorts/`: funções de mídia e pipeline.

## Princípios
1. Usar apenas gameplay própria ou licenciada.
2. Registrar links e datas das fontes factuais.
3. Separar fatos, rumores e opinião.
4. Não inventar acontecimentos, números ou timestamps.
5. Não publicar automaticamente.
6. Não instalar dependências nem contratar serviços sem necessidade e aprovação.
7. Preferir ferramentas locais e gratuitas.
