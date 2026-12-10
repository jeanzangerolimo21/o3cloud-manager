# Implantação do Portal O3Cloud Wiki

## Conteúdo das releases 1.2.19 e 1.2.20

A release 1.2.19 inclui a primeira versão funcional da Wiki: painel de busca e navegação, departamentos, categorias, artigos e versões, revisão e publicação, anexos privados, favoritos, confirmações de leitura, trilhas de onboarding, Matriz RACI, sugestões e auditoria.

A release 1.2.20 acrescenta acompanhamento de ciência obrigatória e aviso por e-mail ao gestor quando alguém sugere alteração em artigo. O acompanhamento é global para Administradores, Diretoria e Administrativo Gestor; gestores e substitutos veem somente suas áreas. A tela mostra os artigos e versões vigentes, totais de confirmação, pendência e atraso, além das datas e do status de cada colaborador. O relatório não concede acesso ao conteúdo do artigo: a leitura do conteúdo continua sujeita às permissões da Wiki.

O Assistente O3Cloud com IA/RAG não está incluído. A integração foi adiada até a escolha de uma solução que mantenha os dados dentro da infraestrutura O3Cloud.

## Ativação

1. Faça o backup do banco de dados conforme o procedimento normal de atualização.
2. Atualize o código para `v1.2.20`. O atualizador aplica a migration `145_wiki_foundation.sql` junto às demais migrations pendentes se ela ainda estiver pendente.
3. Configure `WIKI_ENABLED=1` no `.env` e reinicie o serviço para habilitar o módulo.
4. Em Usuários e Acessos, marque **Acesso ao Portal O3Cloud Wiki** para cada usuário que deve usar a Wiki.
5. No perfil do usuário, conceda `Portal O3Cloud Wiki` como **Leitura** ou **Leitura e edição**. Administradores têm acesso completo enquanto a Wiki estiver habilitada.
6. Confirme que o diretório `/opt/o3cloud-manager/storage/private/wiki` é gravável pelo usuário de serviço e não é servido diretamente pelo Nginx. Os anexos são baixados por rotas autenticadas.

Não há dependências Python adicionais para o módulo Wiki. O limite é 50 MB por arquivo e 5 GB no total da Wiki.

## Auditoria e retenção

A tela **Configurações → Auditoria** permite selecionar retenção local de 15, 30, 60 ou 90 dias, ou envio externo GELF por HTTPS. Os prazos de 180 e 360 dias exigem destino externo. O cron instalado por `deployment/o3cloud-manager.cron` executa o processamento a cada cinco minutos. Para retenção externa, configure o receptor e a retenção correspondente nele; eventos só são marcados como enviados após resposta HTTP 2xx.

## Verificação operacional

- Confirme no log de atualização que a migration 145 foi aplicada.
- Acesse `/wiki` com um usuário habilitado e confirme que a navegação e a busca carregam.
- Confirme que um usuário sem a opção de acesso não vê o item no menu e recebe acesso negado ao abrir a rota diretamente.
- Faça upload e download de um anexo e confirme que `/storage/private/wiki/...` retorna 404.
- Confirme que o cron `auditoria-processar-retencao` está ativo e que a retenção selecionada aparece na tela de Auditoria.

## Documentação funcional

Consulte [a especificação funcional e técnica](../O3Cloud_Wiki_Especificacao_Codex.md) para os requisitos, regras de aprovação e decisões de arquitetura.
