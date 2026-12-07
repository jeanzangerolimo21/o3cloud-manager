# O3Cloud Central — guia operacional implementado

**Referência operacional atual da implementação integrada ao O3Cloud Manager.**
Revisto para a linha publicada até `v1.2.18` (dezembro de 2026). Os documentos
72–80 registram o desenho e as decisões da fase anterior; onde houver diferença,
este guia e o código da release são a referência do comportamento vigente.

## 1. Arquitetura e fluxo de dados

O O3Cloud Central é um módulo Flask dentro do O3Cloud Manager. O Manager mantém
cadastros, tickets, políticas, auditoria e estado de gateways/terminais. O
tráfego TCP de acesso passa diretamente entre o agent e o gateway pfSense; o
Manager não transporta esse tráfego. O gateway só encaminha destinos e portas
presentes na política sincronizada e autorizados para aquele terminal.

```text
O3Cloud Manager (HTTPS, plano de controle)
      ↑ enrollment, política, estado e build
      │
Agent Windows/Linux ── TLS mútuo + TCP ──> Gateway pfSense ──> serviço do cliente
```

O endpoint de administração e enrollment deve ser HTTPS. O endpoint público do
gateway é o endereço/porta que o agent alcança. O endereço de escuta é o IP e a
porta locais em que o processo pfSense abre o listener. Em redes com NAT, por
exemplo, `IP público:1842` pode ser encaminhado para `IP WAN privado:1294`; o
gateway escuta na porta privada e os agents usam a pública. Ajuste também as
regras de firewall e o encaminhamento NAT. A porta SSH administrativa do
pfSense não é o endpoint do túnel.

## 2. Cadastros e serviços

1. Cadastre um gateway ligado a um cliente; o ambiente é opcional. Pode-se
   localizar cliente ou ambiente pela pesquisa da tela.
2. Informe endpoint público, endereço de escuta e, quando aplicável, portal.
   A associação ao ambiente ajuda a limitar a seleção de VMs Proxmox.
3. Publique serviços no gateway: manualmente ou a partir de VM Proxmox vinculada
   ao ambiente. Um serviço define protocolo TCP, destino/IP e porta remota, além
   da porta local que o agent abrirá. Serviços publicados podem ser editados.
4. As referências padrão de portas incluem RDP remoto `3389` com listener local
   `13389` e banco (`BANCO`) em `8745` para destino e listener; TCP genérico não
   presume uma porta. Confira os valores efetivos no cadastro antes de emitir
   tickets.
5. Alterar serviços ou concessões atualiza a política sincronizada. Em geral não
   é necessário reinstalar o agent ou reiniciar manualmente o serviço. Confira a
   sincronização e a conectividade até o destino antes de diagnosticar o túnel.

## 3. Tickets e instalação

Tipos de ticket:

| Tipo | Finalidade |
|---|---|
| `GATEWAY` | cadastrar identidade inicial de gateway pfSense |
| `GATEWAY_UPDATE` | atualizar a identidade/configuração de gateway existente |
| `GATEWAY_REINSTALL` | reinstalar/vincular gateway conforme o fluxo de recuperação |
| `AGENT_LINK` | instalar agent Windows ou Linux, escolher serviços e limitar instalações |

Plataforma e concessões de serviços se aplicam a `AGENT_LINK`; não são campos
para tickets de gateway. Defina validade e limite mínimo de instalações. O
Manager armazena o hash do ticket e apresenta o segredo somente durante a
emissão. A instalação contabilizada ocorre no enrollment bem-sucedido. Revogue
um ticket exposto ou que não deva mais ser usado.

### pfSense

O painel gera um comando de instalação de uso no shell/Diagnostics Prompt. Ele
valida a plataforma, baixa o `.pkg` genérico do Manager por HTTPS, compara o
SHA-256, usa diretório temporário/lock, instala o pacote e executa enrollment
vinculado ao gateway. O pacote é comum aos clientes; o ticket cria a identidade
específica. A URL de enrollment precisa ser HTTPS e alcançável pelo firewall.

Verificações no pfSense:

```sh
service o3central_gateway status
sockstat -4 -l | grep python
grep -o '"listen_address"[^,}]*' /usr/local/etc/o3cloudcentral/gateway.json
tail -n 50 /var/log/o3central-gateway.log
```

O listener deve aparecer no IP/porta de escuta configurados. `Address already
in use` repetido pode indicar processo antigo ou execução duplicada; confirme o
PID real e o socket antes de reiniciar. Mensagens `SSLEOFError` isoladas podem
ser sondagens TCP que não completaram TLS e não provam falha de enrollment.

### Windows

O Manager solicita um build personalizado ao Windows Build Worker, embutindo a
URL do Manager e o ticket daquele agent. O worker compila o `.exe` com Inno
Setup; o painel mostra o status, download e SHA-256. O instalador configura o
serviço `O3CloudCentralAgent` (LocalSystem), instala Python 3.12 x64 quando
necessário (winget ou instalador oficial assinado), registra a identidade com
ACL restrita e inicia o agent. O ícone de systray controla pausar/retomar; sair
do ícone não encerra o serviço.

```powershell
Get-Service O3CloudCentralAgent
Get-Content "$env:ProgramData\O3Cloud Central\agent.log" -Tail 50
Test-NetConnection 127.0.0.1 -Port 13389
```

O RDP local usa o listener definido pelo serviço (padrão documentado: `13389`).
Para inspecionar falha de inicialização, consultar o estado/código com
`Get-CimInstance Win32_Service`, o `agent.log` e o Visualizador de Eventos. O
instalador deve terminar com erro se o serviço não iniciar. Se o SCM informar
que o serviço está marcado para exclusão (`1072`), reinicie o Windows antes de
tentar uma instalação limpa. Não corrija ACLs manualmente como procedimento
normal: execute o instalador como Administrador e use o instalador atualizado.

### Linux

O pacote Linux inclui runtime/dependências necessárias para o build previsto e
o instalador solicita o ticket sem eco; URL e ticket são incorporados ao pacote
personalizado quando emitido pelo fluxo atual. A instalação requer root, cria
identidade protegida e registra `o3cloud-central-agent` no systemd.

```sh
sudo systemctl status o3cloud-central-agent --no-pager
sudo journalctl -u o3cloud-central-agent -n 80 --no-pager
```

O agent informa o IP local observado para a comunicação com o Manager. O IP
remoto observado pelo Manager depende do proxy confiável e dos cabeçalhos
encaminhados corretos.

## 4. Presença, concessões e remoção

Enrollment cria o registro inicial como `CADASTRADO` (terminal) ou `PENDENTE`
(gateway). Só uma sincronização autenticada bem-sucedida marca `ATIVO`. Sem
comunicação válida por mais de três minutos, a presença passa a `OFFLINE`.
Considere também falha de rede, serviço de destino, certificado, política ou
credencial; “ativo” significa comunicação recente com o Manager, não garante
que todo destino TCP esteja acessível.

No detalhe do terminal é possível revisar/alterar serviços concedidos e revogar
o terminal. Revogação bloqueia comunicação/uso; exclusão remove o registro
revogado da tela conforme permissão. Desinstalar em Windows/Linux remove serviço
e credenciais locais, mas não apaga automaticamente o registro remoto: ele fica
offline e pode ser revogado/excluído no painel.

## 5. Worker Windows e builds

O worker é uma VM separada; referência homologada: Windows Server 2022 x64,
Python 3.12 x64 instalado para todos os usuários e Inno Setup 6. O pacote
versionado fica em `agents/windows/build-worker/`. O serviço
`O3CloudCentralBuildWorker` roda como `LocalService`, consulta o Manager por
HTTPS de saída e não precisa de porta de entrada, acesso ao banco ou às redes
dos clientes. O `worker.json` guarda URL, token e ID próprios; log em
`C:\ProgramData\O3Cloud Central Build Worker\worker.log`.

```powershell
Get-Service O3CloudCentralBuildWorker
Get-Content "$env:ProgramData\O3Cloud Central Build Worker\worker.log" -Tail 40
```

Homologação e produção devem usar workers/IDs/tokens separados. Ao clonar VM,
pare o serviço clonado e instale credenciais novas antes de habilitá-lo. A chave
Fernet de build permanece somente no Manager; o worker recebe apenas o token
próprio. Para erros de ACL em instalações antigas, o instalador atualizado
renomeia/preserva diretórios anteriores quando possível; execute PowerShell
elevado e não apague backups antes de guardar configuração/logs necessários.

O executável Windows atual é candidato sem Authenticode; a assinatura foi
deliberadamente adiada até a publicação oficial. Distribua apenas a homologação
controlada, confira o SHA-256 e não desative SmartScreen/antivírus.

## 6. Configuração, PKI e backup

`Configurações > O3Cloud Central` controla o caminho da PKI, chave Fernet de
idempotência, chave de criptografia dos builds, token do worker, habilitação do
builder e versão do agent Windows. Segredos ficam mascarados; a revelação é
explícita e auditada. A configuração persistida é criptografada em
`storage/o3central/runtime-settings.enc`, com chave derivada da `SECRET_KEY` do
Manager. Preserve essa `SECRET_KEY` entre atualizações e restaurações.

Inicialização/verificação administrativa da CA, a partir da raiz do checkout:

```sh
sudo -u o3cloud /opt/o3cloud-manager/venv/bin/flask --app wsgi o3central-pki-status
sudo -u o3cloud /opt/o3cloud-manager/venv/bin/flask --app wsgi o3central-pki-init
```

Use `pki-init` somente quando a CA realmente não estiver inicializada e após
backup/validação do ambiente. Não sobrescreva uma CA operacional: os
certificados/fingerprints existentes dependem dela. Backup consistente inclui
banco O3Central, PKI privada, `runtime-settings.enc`, configuração essencial e
manifestos/artefatos necessários. Proteja e criptografe o backup, guarde-o fora
do Git e restaure banco, PKI e settings como conjunto coerente. Nunca cole
chaves privadas em tickets, logs ou documentação versionada.

## 7. Deploy, Nginx e diagnóstico

Antes da atualização, confira branch/tag, espaço, backup, locks/jobs e estado do
checkout. O atualizador interrompe a operação se houver alterações locais; use
`git status --short` para identificar arquivos antes de preservá-los fora do
checkout ou tratá-los deliberadamente. Não force limpeza de arquivos locais.
Depois da atualização, verifique migrations, `systemctl status
o3cloud-manager.service`, journal e `GET /api/o3central/v1/health`.

O Nginx de cada camada deve aceitar o tamanho do maior artefato mais o overhead
multipart; um limite baixo causa `413 Request Entity Too Large` no upload do
pacote pfSense. Ajuste e valide com `nginx -t` antes do reload. Não configure
desafio interativo Cloudflare nos endpoints de máquina. Para `503
DEPENDENCIA_INDISPONIVEL`, verifique configuração, chave Fernet válida e CA
inicializada no ambiente; não gere outra chave de idempotência sem necessidade.

Checklist rápido:

- `/api/o3central/v1/health` responde `status: ok`;
- CA existe e o status não indica “não inicializada”;
- worker Windows está `Running` e o log não mostra erro persistente de TLS/401;
- gateway está ativo, listener bate com endereço de escuta, sync recente;
- terminal passou de `CADASTRADO` para `ATIVO`, mostra IP e sincroniza política;
- serviços testados por porta local e destino; erros TLS como
  `WRONG_VERSION_NUMBER` normalmente indicam tentar HTTPS contra destino HTTP;
- revogação impede reconexão e a presença offline ocorre após o prazo;
- logs sanitizados não incluem tickets, chaves, bearer tokens ou payloads secretos.

## 8. Permissões da interface

Usuários com leitura veem listagem, detalhes e consultas permitidas; não recebem
ações de alteração. Usuários com edição nas áreas O3Central (ou no grupo
Implantação quando mapeado) podem operar cadastros, tickets, downloads,
revogações de gateway/terminal e concessões conforme a rota. Revogar ticket
segue a permissão de edição de Instaladores. Exclusões são reservadas ao perfil
ADMIN ou usuários com edição de Implantação (e autorização efetiva da rota).
Configuração/revelação de segredos requer permissão específica de configurações;
não é herdada automaticamente pelo grupo Implantação. APIs de máquinas usam
certificados/tokens e não herdam as permissões da interface.

## 9. Rotas de API de máquina implementadas

Prefixo `/api/o3central/v1`; HTTPS obrigatório fora de testes.

| Método/rota | Uso |
|---|---|
| `GET /health` | estado/version do módulo |
| `POST /enroll/gateway` | enrollment do gateway |
| `POST /enroll/agent` | enrollment do agent |
| `POST /gateway/sync` | sincronização gateway/política/telemetria |
| `POST /agent/policy` | política e estado do terminal |
| `GET /install/pfsense/<sha256>/package` | download do pacote referenciado |
| `POST /build-worker/jobs/claim` | worker reivindica build |
| `POST /build-worker/jobs/<id>/complete` | envia EXE e manifesto |
| `POST /build-worker/jobs/<id>/fail` | reporta falha/reagendamento |

O contrato exato de campos, códigos de erro e autenticação está no código
`app/o3central/api.py` e serviços associados. O documento 73 contém o desenho
original e não deve ser tratado como contrato vigente sem confronto com a API.

## Histórico e documentos relacionados

- `72` modelo de dados; migrations aplicadas: 139–143.
- `73` contrato de API original; rotas efetivas resumidas neste guia.
- `74` matriz de permissões em atualização para refletir papéis configuráveis.
- `75–76` decisões de identidade/concorrência; consulte também PKI e worker aqui.
- `77` cadeia de build; detalhes do worker estão neste guia e no README do pacote.
- `78` roteiro de homologação; registre cada resultado com evidência e estado.
- `79` runbook de deploy/restore; confira este guia para os comandos atuais.
- `80` registro histórico de decisões fechadas; diferenças de implementação são
  registradas neste guia e prevalecem operacionalmente.
