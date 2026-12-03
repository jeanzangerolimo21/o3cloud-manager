# O3Cloud Central Linux Agent — laboratório

Pacote experimental para instalação em Linux com systemd.
Não distribuir fora do laboratório. O build produz `dist/o3central-agent-linux-*.tar.gz`.

O instalador detecta Python 3.11/3.12 e, se não encontrar uma versão compatível, tenta instalá-la pelo gerenciador de pacotes da distribuição. A instalação requer root e acesso ao repositório de pacotes. O agente envia o endereço IP local da interface usada para alcançar o Manager no enrollment e em cada sincronização de política.

## Dependência

O build fixa e inclui wheels para `cryptography==50.0.2` e suas dependências.
Não há segredo embutido no pacote. O ticket é fornecido no momento da instalação.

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

O ticket é solicitado sem eco na tela; não o coloque na linha de comando.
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

## Limites do protótipo

O fluxo Linux de laboratório implementa enrollment, sincronização, listener
local em `127.0.0.1` e túnel TCP direto com gateway Linux por TLS mútuo. O agente
Windows também está em desenvolvimento para laboratório. A homologação
funcional/negativa e a assinatura dos artefatos permanecem pendentes. Não use
estes pacotes em produção.
