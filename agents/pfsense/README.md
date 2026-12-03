# O3Central Gateway para pfSense — integração em andamento

Este diretório inicia a integração nativa do gateway TCP/TLS com o ciclo de
serviços do pfSense. O processo usa o mesmo protocolo do gateway Linux de
laboratório: TLS mútuo, certificado do terminal, política sincronizada e acesso
somente a destinos TCP aprovados.

## Arquivos preparados

- `o3central-gateway-wrapper.sh`: executa exclusivamente o runtime Python
  privado do pacote.
- `o3central-gateway.rc`: serviço FreeBSD, usuário sem login e arquivos de
  identidade com acesso restrito.
- `install-gateway.sh`: enrollment interativo por HTTPS, sem ticket na linha de
  comando, e ativação do serviço após o cadastro.
- `info.xml`, `o3central-gateway.xml`, `o3central-gateway.inc` e
  `o3central_gateway_status.php`: metadados e página de estado do pacote.
- O Manager aceita o pacote `.pkg` como candidato e, ao criar um ticket de
  gateway, prepara um único comando `/bin/sh -c` para Shell ou Diagnostics.
  O comando valida FreeBSD/amd64, baixa por HTTPS, verifica SHA-256, usa lock e
  diretório temporário, instala o pacote e faz enrollment com bundle vinculado
  ao UUID do gateway. Uma configuração existente de outro UUID é recusada.

## Estado

O empacotador nativo está em `build-package.sh`. Ele recebe como entrada um
runtime privado já preparado para FreeBSD amd64, valida Python 3.12,
cryptography/cffi, executa uma operação criptográfica real, rejeita links que
escapem do runtime e cria o `.pkg` Zstandard com `pkg create`. Ele instala o
gateway TLS deste repositório e registra os hooks do pacote no pfSense.

O runtime privado pode ser preparado em uma VM FreeBSD 14 amd64 descartável
com `prepare-runtime.sh`. O formato produzido contém `bin/python3.12`, a stdlib em
`lib/python3.12`, `cryptography`, `cffi`, `pycparser` e `provenance.json` na
raiz, além dos avisos/licenças de terceiros em `licenses/`. Não use binários ou
bibliotecas Linux nesse runtime. A proveniência registra o pacote assinado
`compat14x-amd64` e os sistemas-alvo 14/15/16; o runtime ainda só foi executado
no FreeBSD 14 e precisa de homologação nas versões 15/16. Prepare o runtime
na VM com:

```sh
sh ./agents/pfsense/prepare-runtime.sh /caminho/runtime-freebsd
```

Depois de preparar esse diretório, gere o pacote no mesmo builder:

```sh
sh ./agents/pfsense/build-package.sh /caminho/runtime-freebsd ./agents/pfsense/dist
```

O builder FreeBSD 14 gerou `dist/pfSense-pkg-O3CloudCentral-0.1.0.pkg` e o
arquivo foi conferido como pacote Zstandard com manifesto e conteúdo esperados.
O runtime foi executado no FreeBSD 14; o pacote ainda precisa ser instalado e
homologado em uma VM pfSense de laboratório antes do upload como candidato no
Manager. FreeBSD 15/16 também não foi homologado.

O protótipo em `/home/o3cloud/o3cloudcentral-main` serve apenas como referência
para o empacotamento e o ciclo nativo. O gateway dele usa outro protocolo de
transporte; seu código de túnel não deve ser combinado com o protocolo TLS
atual.

## Instalação e identidade

O serviço roda como `_o3central_gateway`. Antes de iniciar, o script rc move os
arquivos de identidade criados pelo enrollment root para esse usuário, mantém a
chave e o token com modo `0600`, torna o diretório gravável somente pelo
serviço e recusa symlinks. A tela de estado identifica o processo Python real
iniciado pelo wrapper.

Compatibilidade e operação no pfSense só poderão ser confirmadas depois de
gerar o pacote e executá-lo em uma VM pfSense de laboratório. Não instale estes
arquivos avulsos em um firewall.
