# DarkShorts Studio V1.2 — Instalação e atualização

Esta é uma distribuição em ZIP com instalador BAT/Python, não um MSI/EXE.
A versão preserva o painel e as funcionalidades validadas na V1.1.

## Atualizar a instalação existente (recomendado)

1. Aguarde a conclusão de todos os trabalhos em andamento e feche o painel.
2. Copie o ZIP para a pasta principal do projeto, onde estão .venv e workspace.
3. No Windows PowerShell 5.1:

```powershell
cd "D:\Softwares\Shorts\fortnite-dark-channel-mvp\DarkShorts"
Expand-Archive -LiteralPath .\darkshorts_v1_2.zip -DestinationPath .\_instalador_v1_2 -Force
.\_instalador_v1_2\INSTALAR_ATUALIZAR.bat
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
O instalador copia o aplicativo, detector legado 2.3, detector novo 2.4 e narrador opcional, cria a .venv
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
A V1.2 continua a respeitar as configurações de Auto-clean existentes.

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

- 13 testes automatizados do instalador, integridade e reversão de arquivos.
- 65 testes automatizados do Studio (41 regressão e 24 novos).
- Comparação dos planos V1.1 e V1.2 sobre dois relatórios reais de análises
  anteriores, sem reprocessar as gameplays.
- Pipeline completo com detector 2.4, OCR complementar e FFmpeg em vídeo
  sintético estático sem áudio. Recuperou uma janela que não tinha sido
  detectada pelo audiovisual e gerou MP4 H.264 1080x1920.
- A instalação guiada e restauração utilizam o mecanismo aprovado na V1.1.

Consulte LEIA-ME_V1.2.md na pasta instalada para os detalhes do novo seletor,
perfis de qualidade, resultados e limitações. Testado em Linux; a integração
Windows/NVIDIA e a avaliação visual em gameplays reais exigem validação local.
Não há executável MSI/EXE neste pacote.
