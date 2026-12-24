# DarkShorts Studio V1.1
Instalação e atualização local no Windows. Use o instalador do pacote V1.1.
Abra INICIAR_DARKSHORTS.bat com dois cliques. Mantenha a janela do servidor aberta.
Para diagnóstico e regressão, execute TESTAR_DARKSHORTS.bat.

São mantidas a interface e as funções aprovadas na V1.0. O aplicativo usa a
pasta workspace da instalação, inclusive banco SQLite, mídia e presets.
A versão nova é registrada como studio_version 1.1 nos relatórios.

Requisitos: Python 3.10 ou superior (com venv/pip), FFmpeg e ffprobe no PATH,
Pillow. Tesseract com por/eng é fortemente recomendado. Narração é opcional,
usa edge-tts e serviço externo; Gameplay e Editorial não dependem disso.
Não são necessários privilégios administrativos para instalar em uma pasta
gravável. Nenhum driver ou ferramenta do sistema é instalado automaticamente.

A pasta .darkshorts_backups guarda versões anteriores do código, não cópias das
gameplays. O instalador nunca atualiza automaticamente um detector ou narrador
existente. Para voltar à versão anterior, feche o painel e use
RESTAURAR_VERSAO.bat no pacote do instalador. O workspace não será revertido.

Para instalar em outro computador, execute o instalador naquele computador e
selecione uma pasta nova. Não copie uma .venv de outro caminho ou computador.
Relatórios antigos e IDs de revisão podem depender de caminhos absolutos:
transferir projetos com todas as revisões/exportações entre pastas não foi
implementado. Uma instalação nova funciona de uma pasta escolhida pelo usuário.
