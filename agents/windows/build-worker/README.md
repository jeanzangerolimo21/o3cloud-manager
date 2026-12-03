# Worker Windows de build do O3Cloud Central

Pacote Worker versão **0.1.4**. Esta versão aceita os assets de marca (`o3cloud-icon.png` e `o3cloud-icon.ico`) enviados pelas fontes atuais do Manager e registra as últimas linhas do Inno Setup em caso de falha, ocultando o ticket e a URL do Manager.

## Requisitos da VM

- Windows Server 2022 Standard x64, com Desktop Experience e atualizações aplicadas.
- 2 vCPU, 4 GB RAM e 40 GB de disco como ponto de partida.
- Python 3.12 x64 instalado para todos os usuários em `Program Files`, com launcher `py.exe`, e Inno Setup 6.
- Saída HTTPS para a URL configurada em `manager_url`; nenhuma conexão de entrada do Manager é necessária.
- A VM não precisa acessar o banco, Proxmox, pfSense ou redes dos clientes.

## Preparar o Manager

1. Publique a versão do O3Cloud Manager que contém a fila/API de build.
2. Aplique a migration `143_create_o3central_windows_build_jobs.sql`.
3. Gere uma chave Fernet e um token forte para o worker:

       venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
       venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(48))'

4. Configure no `.env` do Manager, mantendo a chave Fernet somente nele. Para preparar o worker, deixe a opção desabilitada; ative-a depois de confirmar que o serviço Windows está conectado:

       O3CENTRAL_WINDOWS_BUILDER_ENABLED=0
       O3CENTRAL_BUILD_ENCRYPTION_KEY=<chave Fernet gerada>
       O3CENTRAL_BUILD_WORKER_TOKEN=<token aleatório gerado>

5. Confirme que `PUBLIC_BASE_URL` contém a URL HTTPS que os terminais clientes usam e reinicie o serviço do Manager.

## Instalar o worker

Abra PowerShell como Administrador na pasta extraída deste pacote:

    .\install-worker.ps1 -ManagerUrl "https://manager.exemplo.com.br"

O script pede o token do worker como entrada protegida. Cole o mesmo valor configurado em `O3CENTRAL_BUILD_WORKER_TOKEN`. O serviço é registrado como `NT AUTHORITY\LocalService`; a configuração em `C:\ProgramData\O3Cloud Central Build Worker\worker.json` tem ACL restrita. O log fica em `worker.log` na mesma pasta.

O serviço consulta o Manager a cada oito segundos, compila somente o script Inno Setup fixo enviado pelo Manager, devolve o EXE e o SHA-256 e apaga a pasta temporária. Não envia o ticket aos logs.

Depois que o serviço aparecer como `Running` e o arquivo `worker.log` indicar conexão sem erros TLS/autenticação, altere `O3CENTRAL_WINDOWS_BUILDER_ENABLED=1` no `.env` do Manager e reinicie o serviço do Manager. Só então gere um novo ticket AGENT_LINK Windows para validar a fila.

## Firewall

- Permita saída TCP 443 da VM para a URL HTTPS do Manager e saída necessária para Windows Update/Python, conforme sua política.
- Não publique portas de entrada para o worker. Restrinja eventual RDP à rede administrativa.
- Não libere acesso do worker ao MySQL ou aos equipamentos dos clientes.

## Verificação e remoção

    Get-Service O3CloudCentralBuildWorker
    Get-Content "$env:ProgramData\O3Cloud Central Build Worker\worker.log" -Tail 30

Para remover o serviço, execute `uninstall-worker.ps1` como Administrador. A configuração e os logs são preservados para permitir auditoria; apague a pasta `C:\ProgramData\O3Cloud Central Build Worker` somente depois de guardar o necessário e retirar o token do `.env` do Manager.

O token de enrollment está embutido no EXE personalizado e pode ser extraído por quem obtiver o arquivo. Use validade curta, limite mínimo de instalações e revogue o ticket se o instalador for exposto.
