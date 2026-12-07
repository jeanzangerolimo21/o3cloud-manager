# O3Central integrado - matriz de permissoes

Esta matriz resume o comportamento atual da release. A atribuição efetiva é
configurável por usuário/perfil no Manager; a autorização é validada nas rotas,
mesmo quando um botão não aparece na interface.

## Chaves de menu

| Chave | Leitura | Edicao |
|---|---|---|
| o3central_dashboard | indicadores e estados | nao adiciona escrita |
| o3central_gateways | listar e detalhar sem credenciais | criar e editar configuracao comum |
| o3central_servicos | listar destinos e divergencias | criar, editar e inativar |
| o3central_terminais | listar, detalhar e ver concessoes | alterar servicos permitidos |
| o3central_instaladores | listar tickets sem token | gerar e revogar tickets/downloads |
| o3central_configuracoes | ver parâmetros não secretos | alterar configurações e revelar segredos com auditoria |

Edição em uma área O3Central ou no menu Implantação (para rotas mapeadas)
permite as respectivas operações. Exclusão requer perfil ADMIN ou edição de
Implantação. Configurações/segredos têm permissão própria e não são concedidos
automaticamente a Implantação.

## Matriz por acao

| Acao | Dashboard | Gateways | Servicos | Terminais | Instaladores | Sensivel |
|---|---:|---:|---:|---:|---:|---:|
| Ver dashboard | L | - | - | - | - | nao |
| Ver gateway | - | L | - | - | - | nao |
| Criar/editar gateway | - | E | - | - | - | nao |
| Revogar gateway | - | E | - | - | - | edição da área |
| Ver/criar servico | - | L | L/E | - | - | nao |
| Editar serviço | - | - | E | - | - | não |
| Ver terminal | - | - | - | L | - | nao |
| Alterar concessões | - | - | - | E | - | não |
| Revogar terminal | - | - | - | E | - | edição da área |
| Gerar ticket | - | L | L | - | E | sim |
| Revogar ticket | - | - | - | - | E | edição da área |
| Excluir registro revogado | - | E* | - | E* | E* | ADMIN ou Implantação |
| Ver auditoria | permissao de auditoria existente | | | | | nao |

L = LEITURA; E = EDICAO.

`E*` é condicionado à permissão de exclusão. Usuários com somente leitura podem
consultar listagens/detalhes permitidos, sem ações de escrita. O grupo
Implantação é alternativa de edição para gateways, serviços, terminais e
instaladores em rotas explicitamente mapeadas.

## Regras contextuais

- Permissao de menu nao elimina validacao de cliente, ambiente e gateway.
- O usuario nao recebe token ja emitido, mesmo sendo ADMIN.
- Comando de instalacao e revelado somente na criacao/rotacao autorizada.
- Downloads administrativos geram evento de auditoria.
- A tela de configurações fica em Configurações e exige a permissão
  `o3central_configuracoes`; segredos só são enviados ao navegador após clicar
  no ícone de olho, para usuários com nível EDICAO. A revelação é auditada.
- Por padrão, somente perfis administrativos têm acesso. Conceda essa permissão
  explicitamente a outros perfis que devam operar o worker.
- POST sem CSRF e bloqueado antes do service.
- APIs de maquina nao usam perfis de usuario; usam identidade propria e escopo
  fixo do gateway/terminal.

## Atribuição inicial e exceções

- ADMIN: acesso administrativo amplo conforme as permissões do Manager.
- Os demais perfis/grupos recebem acesso conforme configuração da instalação;
  verifique as permissões efetivas no painel antes de conceder operação.
- Implantação tem alternativas de edição nas rotas indicadas no código
  `app/core/access_control.py`.

Seeds de migrations não devem sobrescrever personalizações existentes.

## Eventos de auditoria

Padrao de acoes: `O3CENTRAL_GATEWAY_CRIADO`, `_ATUALIZADO`, `_ROTACIONADO`,
`_REVOGADO`; `O3CENTRAL_SERVICO_CRIADO`, `_ATUALIZADO`, `_INATIVADO`;
`O3CENTRAL_TERMINAL_PERMISSOES_ATUALIZADAS`, `_REVOGADO`;
`O3CENTRAL_TICKET_CRIADO`, `_ARTEFATO_BAIXADO`, `_REVOGADO`.

Detalhes permitidos: IDs, cliente, plataforma, contagens, status e motivo.
Detalhes proibidos: token, Authorization, senha, chave privada e payload bruto.
