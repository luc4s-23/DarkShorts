# DarkShorts Studio V1.1 — Instalação e atualização

Esta é uma distribuição em ZIP com instalador BAT/Python, não um MSI/EXE.
A versão preserva o painel e as funcionalidades validadas na V1.0.

## Atualizar a instalação existente (recomendado)

1. Aguarde a conclusão de todos os trabalhos em andamento e feche o painel.
2. Copie o ZIP para a pasta principal do projeto, onde estão .venv e workspace.
3. No Windows PowerShell 5.1:

```powershell
cd "D:\Softwares\Shorts\fortnite-dark-channel-mvp\DarkShorts"
Expand-Archive -LiteralPath .\darkshorts_v1_1.zip -DestinationPath .\_instalador_v1_1 -Force
.\_instalador_v1_1\INSTALAR_ATUALIZAR.bat
```

Confirme a pasta exibida (Enter aceita a sugestão); digite s quando solicitado.
Se o instalador finalizar com sucesso, pressione uma tecla para sair.
Na pasta principal, rode TESTAR_DARKSHORTS.bat e INICIAR_DARKSHORTS.bat.

**Não extraia payload diretamente por cima da instalação.** Execute o instalador
para que o backup, a verificação e a preservação dos módulos sejam aplicados.

## Instalação nova em outro computador

Requisitos prévios:
- Windows 10/11 com Python 3.10+ (incluindo venv e pip).
- FFmpeg e ffprobe disponíveis no PATH, ou ambos os executáveis em
  tools/ffmpeg/bin dentro da pasta de destino.
- Tesseract OCR com idioma português e inglês (recomendado); pode estar no PATH,
  no local padrão de instalação ou em tools/tesseract dentro da pasta de destino.
- Pillow será verificado. Caso não esteja instalado na .venv, o instalador
  solicitará autorização para baixar via pip. Se negar, basta executar novamente
  quando estiver pronto. Se a instalação de pacotes falhar, execute novamente.
- GPU e drivers opcionais. O aplicativo detecta encoders e usa CPU como fallback.

Extraia o ZIP em uma pasta temporária. Abra INSTALAR_ATUALIZAR.bat e informe
uma pasta nova (por exemplo D:\DarkShorts ou C:\Users\SeuNome\DarkShorts).
O instalador copia o aplicativo, detector 2.3 e narrador opcional, cria a .venv
quando necessário e valida as dependências. O sistema cria workspace ao iniciar.
Não instala Python, FFmpeg, Tesseract ou drivers automaticamente.

A narração usa o serviço Edge TTS e exige rede e a biblioteca edge-tts. É
opcional. Para preparar a narração ao instalar, use:

```powershell
.\INSTALAR_ATUALIZAR.bat --with-voice
```

Gameplay e Editorial continuam locais e não exigem API paga.

Se uma .venv copiada estiver inválida, o instalador não a apagará. Renomeie
a pasta para .venv_antiga, então execute novamente para criar um ambiente novo.
Não copie a .venv entre computadores. Se precisar trocar de computador,
faça uma instalação nova no destino. **A migração de projetos antigos entre
caminhos não está implementada**: manifests e identificadores de revisão
das versões existentes podem depender de caminhos absolutos. Não apague
nem mova o workspace original com a expectativa de uma migração automática.

## Segurança e reversão

O pacote verifica SHA-256 dos arquivos contra o manifesto interno (integridade,
não assinatura digital). Se o pacote estiver incompleto, ele é recusado.
O painel precisa estar encerrado (porta local 8765 livre). Atualizações ficam
bloqueadas durante a execução de outro instalador.

A pasta .darkshorts_backups contém versões anteriores dos arquivos do Studio.
Os arquivos darkshorts/media.py, darkshorts/__init__.py e voice_engine.py só são
instalados quando ausentes. Todos os outros scripts externos, config, workspace,
presets, vídeos, banco SQLite, exportações e os arquivos da legacy são preservados.
O instalador não toca neles. Apenas prepara .venv quando necessário.
A V1.1 continua a respeitar as configurações de Auto-clean existentes.

Se houver falha de cópia ou diagnóstico, o instalador tenta restaurar o código
anterior automaticamente. Em interrupção abrupta, verifique transaction.json
em .darkshorts_backups; se houver recovery_required ou applying, não abra o
painel até conferir a situação. A exclusão manual do arquivo
.darkshorts_setup.lock só deve ser feita após confirmar que nenhum instalador
está ativo. Não remova backups até concluir a validação.

Para voltar à versão anterior: feche o painel, abra RESTAURAR_VERSAO.bat da
pasta do instalador, confirme destino e operação. O backup mais recente com
código anterior completo é restaurado, e o código substituído também é
guardado. Essa operação não reverte o workspace nem a .venv.

## Validação nesta entrega

- 13 testes automatizados de instalação, integridade, permissões de downloads,
  preservação de arquivos, atualização, restauração, falhas e porta ocupada.
- 41 testes de regressão do Studio V1.0, adaptados à V1.1.
- Instalação limpa em pasta com espaços, utilizando .venv criada no teste
  com bibliotecas disponíveis localmente, sem downloads.
- Pipeline completo com detector 2.3, OCR e FFmpeg: vídeo sintético,
  reconhecimento de eliminação e saída H.264 1080x1920 com áudio AAC.
- Atualização de uma instalação de teste V1.0 com produção, fila, revisão
  aprovada e exportação; 43 arquivos comparados por hash, sem alteração.
- Restauração da V1.0, conferência da galeria, fila e exportações.

Executado em Linux. Os BAT e a integração Windows/NVIDIA continuam sujeitos
ao teste de aceitação na máquina do usuário. O serviço de narração não foi
consultado. Não há executável MSI/EXE neste pacote.

Testes de regressão na pasta instalada: TESTAR_DARKSHORTS.bat.
Testes do instalador (opcional, na pasta extraída): python -m unittest -v test_instalador.
