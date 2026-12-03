# O3Cloud Central Agent para Windows — candidato de laboratório

O instalador pode ser genérico ou personalizado para um ticket AGENT_LINK. O
personalizado recebe `ManagerUrl` e `EnrollmentTicket` no build, não pede esses
dados ao usuário e usa os limites e permissões aplicados pelo Manager. Como o
ticket fica dentro do executável, use validade curta e o menor limite de
instalações necessário; revogue o ticket se o arquivo for perdido ou exposto.

## Requisitos

- Windows 10/11 x64;
- PowerShell 5.1 ou superior aberto como Administrador;
- Python 3.12 x64. Se não estiver instalado, o assistente tenta instalar pelo
  winget e, se necessário, baixa o instalador oficial e valida sua assinatura
  digital antes de executá-lo silenciosamente;
- acesso HTTPS ao Manager e conectividade do host Windows ao gateway.

## Build do instalador

O executável precisa ser compilado em Windows com Inno Setup 6. O workflow
GitHub Actions deste projeto faz o build genérico e publica executável e
manifesto SHA-256 como artefatos do workflow. Em uma estação Windows com Inno
Setup instalado, o build genérico pode ser feito com:

    .\build-installer.ps1 -Version 0.2.0

Um build personalizado por ticket usa:

    .\build-installer.ps1 -Version 0.2.1 -ManagerUrl "https://manager.exemplo.com.br" -EnrollmentTicket "TOKEN_AGENT_LINK"

O arquivo recebe sufixo derivado do hash do ticket para não sobrescrever outro
instalador personalizado da mesma versão. Não publique instaladores
personalizados como um artefato candidato genérico.

O arquivo gerado fica em dist/ e deve acompanhar a release do Manager para ser
registrado automaticamente quando uma instalação Windows for criada.

## Instalação

Execute o instalador `.exe` personalizado recebido para aquela instalação. Ele
já conhece a URL HTTPS e o ticket. O build genérico continua pedindo a URL e o
token como alternativa de desenvolvimento.

O instalador solicita o token sem incluí-lo na linha de comando e registra a
identidade em C:\ProgramData\O3Cloud Central com ACL restrita. O serviço Windows
O3CloudCentralAgent roda como SYSTEM e inicia com o Windows. O systray permite
iniciar ou parar a atividade do agente. Ao parar pelo systray, o serviço permanece
registrado e aguardando; use Iniciar agente para retomar. Sair do systray fecha
somente o ícone e não para o agente. O log fica em
C:\ProgramData\O3Cloud Central\agent.log.

Para remover o agente, execute uninstall.ps1 como Administrador. O desinstalador
para e remove o serviço, apaga a identidade e as credenciais locais para permitir
uma instalação limpa posterior e preserva o arquivo de log. O registro remoto
permanece no Manager; ele passa para OFFLINE após o prazo sem comunicação. Revogue
o terminal no Manager para invalidá-lo imediatamente e exclua-o depois se desejar.

Este pacote é candidato sem Authenticode e destina-se somente a desenvolvimento
e homologação controlada. Não desative SmartScreen, antivírus nem políticas de
execução para instalá-lo. A promoção para distribuição a clientes exige assinatura
Authenticode e homologação da instalação, execução, controles do systray e remoção
em Windows suportado.

O ZIP produzido pelo build.py é apenas um bundle de fontes para diagnóstico;
não o envie a usuários finais.
