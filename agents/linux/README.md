# O3Cloud Central Linux Agent

Pacote de instalação Linux com systemd. A distribuição efetiva depende do
estado/aprovação do artefato no Manager. O build produz
`dist/o3central-agent-linux-*.tar.gz`.

O instalador detecta Python 3.11/3.12 e, se não encontrar uma versão compatível, tenta instalá-la pelo gerenciador de pacotes da distribuição. A instalação requer root e acesso ao repositório de pacotes. O agente envia o endereço IP local da interface usada para alcançar o Manager no enrollment e em cada sincronização de política.

## Dependência

O build genérico fixa e inclui wheels para `cryptography==50.0.2` e suas
dependências, sem segredo de cliente. O fluxo do Manager cria um pacote
personalizado por ticket AGENT_LINK e inclui os dados de enrollment daquele
ticket; trate esse pacote como credencial e não o redistribua.

## Instalação

O pacote genérico é gerado com `bash build.sh` e fica em `dist/`. Inclua a
versão candidata na release do Manager para que ela possa ser registrada no
ambiente implantado. A tela de criação da instalação registra o pacote incluído
automaticamente quando necessário e mostra o download e SHA-256 junto ao ticket.

Depois de baixar o pacote no terminal Linux, compare `sha256sum <arquivo.tar.gz>`
com o SHA-256 exibido no Manager. Em seguida, extraia o arquivo e valide os
checksums internos antes de executar:

```sh
sha256sum -c SHA256SUMS
tar -xzf o3central-agent-linux-*.tar.gz
sudo ./install.sh --manager https://manager.exemplo.com
```

O pacote personalizado contém os dados de enrollment daquele ticket; proteja o
arquivo e não o reutilize ou distribua além do limite emitido.
O instalador cria o usuário de sistema `o3central`, instala dependências offline
e grava a identidade em `/etc/o3cloud-central` com permissão restrita.

Para uma VM Linux usada como gateway de laboratório, execute
`sudo ./install-gateway.sh --manager https://manager.exemplo.com` no mesmo
pacote. A porta TCP configurada em `endereco_escuta` deve alcançar essa
VM; o firewall/NAT precisa encaminhar somente essa porta. O gateway exige TLS
mútuo, valida o fingerprint de cada terminal e só encaminha serviço e destino
presentes no snapshot vigente do Manager.

O agente cria localmente uma chave ECDSA P-256, envia somente a chave pública,
valida o certificado assinado pela CA recebida, grava a identidade com modo
`0600` e inicia consultas periódicas de política.

Para operação, remoção e diagnóstico, consulte
[`docs/81-O3CENTRAL-GUIA-OPERACIONAL-IMPLEMENTADO.md`](../../docs/81-O3CENTRAL-GUIA-OPERACIONAL-IMPLEMENTADO.md).
