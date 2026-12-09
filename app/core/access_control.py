from flask import abort, current_app, flash, has_request_context, redirect, request, session, url_for

from app.core.logging_config import get_logger

ADMINISTRATIVO_GESTOR = "ADMINISTRATIVO_GESTOR"
ADMINISTRATIVO_COLABORADOR = "ADMINISTRATIVO_COLABORADOR"
PERFIS_COM_EXCLUSAO = frozenset(("ADMIN", "DIRETORIA", "ADMINISTRATIVO_GESTOR"))
MARCADORES_ENDPOINT_EXCLUSAO = ("excluir", "desativar", "inativar", "remover")
ENDPOINTS_EXCLUSAO_COM_EDICAO = frozenset((
    "implantacao.excluir_anexo_senha_cofre",
    "wiki.excluir_departamento",
    "wiki.excluir_categoria",
    "wiki.excluir_responsabilidade",
    "o3central.excluir_terminal_revogado",
    "o3central.excluir_ticket",
    "o3central.excluir_gateway_revogado",
))
ENDPOINTS_INTERACAO_USUARIO = frozenset(("wiki.favorito", "wiki.confirmar_leitura", "wiki.sugerir_alteracao", "wiki.concluir_etapa_trilha", "wiki.atualizar_progresso"))

from app.repositories.auth_repository import AuthRepository


security_logger = get_logger("security")


MENU_PERMISSOES = (
    {"grupo": "Geral", "key": "visao_geral", "label": "Visao Geral"},
    {"grupo": "Administrativo", "key": "administrativo", "label": "Administrativo"},
    {"grupo": "Administrativo", "key": "administrativo_aso", "label": "Agendamento ASO"},
    {"grupo": "Cadastros", "key": "ambientes", "label": "Ambientes"},
    {"grupo": "Cadastros", "key": "implantadores", "label": "Implantadores"},
    {"grupo": "Cadastros", "key": "clientes", "label": "Clientes"},
    {"grupo": "Cadastros", "key": "catalogo_comercial", "label": "Catalogo Comercial"},
    {"grupo": "Cadastros", "key": "tabela_precos", "label": "Tabela de Precos"},
    {"grupo": "Cadastros", "key": "recursos_servidor", "label": "Recursos de Servidor"},
    {"grupo": "Cadastros", "key": "produtos_fechados", "label": "Produtos Fechados"},
    {"grupo": "Cadastros", "key": "dimensionamento_tecnico", "label": "Dimensionamento Tecnico"},
    {"grupo": "Cadastros", "key": "regras_campanhas", "label": "Regras Campanhas"},
    {"grupo": "Financeiro", "key": "dashboard_executivo", "label": "Dashboard Executivo"},
    {"grupo": "Financeiro", "key": "produtos_clientes", "label": "Produtos por Cliente"},
    {"grupo": "Financeiro", "key": "faturamento", "label": "Faturamento"},
    {"grupo": "Financeiro", "key": "receitas_servidor", "label": "Receitas por Servidor"},
    {"grupo": "Financeiro", "key": "reajustes_contratuais", "label": "Reajustes Contratuais"},
    {"grupo": "Financeiro", "key": "comissoes", "label": "Premiações"},
    {"grupo": "Financeiro", "key": "inadimplentes", "label": "Inadimplentes"},
    {"grupo": "Financeiro", "key": "cancelamentos", "label": "Cancelamentos"},
    {"grupo": "Financeiro", "key": "contratos", "label": "Contratos"},
    {"grupo": "CRM Comercial", "key": "leads", "label": "Leads"},
    {"grupo": "CRM Comercial", "key": "eventos_participante_manual", "label": "Eventos - Participante Manual"},
    {"grupo": "CRM Comercial", "key": "contatos", "label": "Contatos"},
    {"grupo": "CRM Comercial", "key": "oportunidades", "label": "Oportunidades"},
    {"grupo": "CRM Comercial", "key": "pipeline_comercial", "label": "Pipeline Comercial"},
    {"grupo": "CRM Comercial", "key": "propostas", "label": "Propostas"},
    {"grupo": "CRM Comercial", "key": "sucesso_cliente", "label": "Sucesso do Cliente"},
    {"grupo": "CRM Comercial", "key": "dashboard_comercial", "label": "Dashboard Comercial"},
    {"grupo": "CRM Comercial", "key": "parceiros", "label": "Parceiros"},
    {"grupo": "Operacoes", "key": "implantacao", "label": "Implantacao"},
    {"grupo": "Operacoes", "key": "kanban_implantacao", "label": "Kanban Implantacao"},
    {"grupo": "Operacoes", "key": "licencas_o3web", "label": "Licencas O3Web"},
    {"grupo": "Operacoes", "key": "faixas_rede", "label": "Faixas de Rede"},
    {"grupo": "Operacoes", "key": "cofre_senhas", "label": "Cofre de Senhas"},
    {"grupo": "Infraestrutura", "key": "clusters", "label": "Clusters"},
    {"grupo": "Infraestrutura", "key": "nodes", "label": "Nodes"},
    {"grupo": "Infraestrutura", "key": "maquinas_virtuais", "label": "Maquinas Virtuais"},
    {"grupo": "Infraestrutura", "key": "containers", "label": "Containers"},
    {"grupo": "Infraestrutura", "key": "proxmox_agendamentos", "label": "Agendamentos Proxmox"},
    {"grupo": "Infraestrutura", "key": "backups_pbs", "label": "Backups PBS"},
    {"grupo": "Infraestrutura", "key": "monitoramento_zabbix", "label": "Monitoramento Zabbix"},
    {"grupo": "Infraestrutura", "key": "backup_nas", "label": "Backup NAS"},
    {"grupo": "Relatorios", "key": "relatorios", "label": "Relatorios"},
    {"grupo": "Operacoes", "key": "base_conhecimento", "label": "Base de Conhecimento"},
    {"grupo": "Destaque", "key": "wiki", "label": "Portal O3Cloud Wiki"},
    {"grupo": "Operacoes", "key": "o3central_dashboard", "label": "O3Central - Dashboard"},
    {"grupo": "Operacoes", "key": "o3central_gateways", "label": "O3Central - Gateways"},
    {"grupo": "Operacoes", "key": "o3central_servicos", "label": "O3Central - Servicos"},
    {"grupo": "Operacoes", "key": "o3central_terminais", "label": "O3Central - Terminais"},
    {"grupo": "Operacoes", "key": "o3central_instaladores", "label": "O3Central - Instaladores"},
    {"grupo": "Configuracoes", "key": "usuarios_acessos", "label": "Usuarios e Acessos"},
    {"grupo": "Configuracoes", "key": "servicos_email", "label": "Servicos de Email"},
    {"grupo": "Configuracoes", "key": "integracoes_negocio", "label": "Integracoes de Negocio"},
    {"grupo": "Configuracoes", "key": "integracoes_tecnicas", "label": "Integracoes Tecnicas"},
    {"grupo": "Configuracoes", "key": "auditoria", "label": "Auditoria"},
    {"grupo": "Configuracoes", "key": "cache_sistema", "label": "Retencao de Cache"},
    {"grupo": "Configuracoes", "key": "sincronismos_agendados", "label": "Automacoes de Sincronismo"},
    {"grupo": "Configuracoes", "key": "backups_sistema", "label": "Backups do Sistema"},
    {"grupo": "Configuracoes", "key": "atualizacoes_sistema", "label": "Atualizacoes do Sistema"},
    {"grupo": "Configuracoes", "key": "o3central_configuracoes", "label": "O3Cloud Central"},
)

TODAS_PERMISSOES = frozenset(item["key"] for item in MENU_PERMISSOES)

ENDPOINT_PERMISSOES = {
    "administrativo.aso": "administrativo_aso",
    "administrativo.novo_colaborador_aso": "administrativo_aso",
    "administrativo.detalhe_colaborador_aso": "administrativo_aso",
    "administrativo.editar_colaborador_aso": "administrativo_aso",
    "administrativo.excluir_colaborador_aso": "administrativo_aso",
    "administrativo.criar_lembrete_aso": "administrativo_aso",
    "administrativo.anexar_exames_aso": "administrativo_aso",
    "administrativo.excluir_exame_aso": "administrativo_aso",
    "administrativo.excluir_lembrete_aso": "administrativo_aso",
    "administrativo": "administrativo",
    "financeiro.dashboard": "visao_geral",
    "financeiro.dashboard_executivo": "dashboard_executivo",
    "financeiro.produtos_clientes": "produtos_clientes",
    "financeiro.faturamentos": "faturamento",
    "financeiro.receitas_servidor": "receitas_servidor",
    "financeiro.reajustes_contratuais": "reajustes_contratuais",
    "financeiro.reajustes_contratuais_configuracao": "reajustes_contratuais",
    "financeiro.reajustes_contratuais_verificar": "reajustes_contratuais",
    "financeiro.comissoes": "comissoes",
    "financeiro.pagamento_campanhas": "comissoes",
    "financeiro.exportar_pagamento_campanhas_csv": "comissoes",
    "financeiro.relatorio_pagamento_campanhas_pdf": "comissoes",
    "financeiro.recibo_pagamento_campanhas_pdf": "comissoes",
    "financeiro.enviar_email_pagamento_campanha": "comissoes",
    "financeiro.calcular_comissao": "comissoes",
    "financeiro.exportar_modelo_faturamentos_csv": "faturamento",
    "financeiro.inadimplentes": "inadimplentes",
    "financeiro.nova_inadimplencia": "inadimplentes",
    "financeiro.pesquisar_contratos_inadimplencia": "inadimplentes",
    "financeiro.visualizar_inadimplencia": "inadimplentes",
    "financeiro.liberar_inadimplencia": "inadimplentes",
    "financeiro.excluir_inadimplencia": "inadimplentes",
    "financeiro.cancelamentos": "cancelamentos",
    "financeiro.novo_cancelamento": "cancelamentos",
    "financeiro.pesquisar_contratos_cancelamento": "cancelamentos",
    "financeiro.visualizar_cancelamento": "cancelamentos",
    "financeiro.reenviar_cancelamento": "cancelamentos",
    "contratos": "contratos",
    "ambientes.index": "ambientes",
    "ambientes.novo": "ambientes",
    "ambientes.visualizar": "ambientes",
    "ambientes.editar": "ambientes",
    "ambientes.excluir": "ambientes",
    "ambientes.implantadores": "implantadores",
    "ambientes.novo_implantador": "implantadores",
    "ambientes.editar_implantador": "implantadores",
    "ambientes.excluir_implantador": "implantadores",
    "clientes": "clientes",
    "catalogo.index": "catalogo_comercial",
    "catalogo.importar_catalogo": "catalogo_comercial",
    "catalogo.listar_categorias": "catalogo_comercial",
    "catalogo.nova_categoria": "catalogo_comercial",
    "catalogo.visualizar_categoria": "catalogo_comercial",
    "catalogo.editar_categoria": "catalogo_comercial",
    "catalogo.desativar_categoria": "catalogo_comercial",
    "catalogo.listar_modelos": "catalogo_comercial",
    "catalogo.novo_modelo": "catalogo_comercial",
    "catalogo.visualizar_modelo": "catalogo_comercial",
    "catalogo.editar_modelo": "catalogo_comercial",
    "catalogo.desativar_modelo": "catalogo_comercial",
    "catalogo.listar_faixas": "tabela_precos",
    "catalogo.nova_faixa": "tabela_precos",
    "catalogo.visualizar_faixa": "tabela_precos",
    "catalogo.editar_faixa": "tabela_precos",
    "catalogo.desativar_faixa": "tabela_precos",
    "catalogo.listar_tabela_precos": "tabela_precos",
    "catalogo.exportar_tabela_precos_csv": "tabela_precos",
    "catalogo.listar_recursos_servidor": "recursos_servidor",
    "catalogo.novo_recurso_servidor": "recursos_servidor",
    "catalogo.visualizar_recurso_servidor": "recursos_servidor",
    "catalogo.editar_recurso_servidor": "recursos_servidor",
    "catalogo.desativar_recurso_servidor": "recursos_servidor",
    "catalogo.listar_produtos": "produtos_fechados",
    "catalogo.novo_produto": "produtos_fechados",
    "catalogo.visualizar_produto": "produtos_fechados",
    "catalogo.editar_produto": "produtos_fechados",
    "catalogo.desativar_produto": "produtos_fechados",
    "catalogo.custos_produtos": "produtos_fechados",
    "catalogo.exportar_custos_produtos_csv": "produtos_fechados",
    "catalogo.listar_servidores": "dimensionamento_tecnico",
    "catalogo.novo_servidor": "dimensionamento_tecnico",
    "catalogo.visualizar_servidor": "dimensionamento_tecnico",
    "catalogo.editar_servidor": "dimensionamento_tecnico",
    "catalogo.desativar_servidor": "dimensionamento_tecnico",
    "leads": "leads",
    "eventos": "leads",
    "eventos.novo_participante": "eventos_participante_manual",
    "contatos": "contatos",
    "oportunidades": "oportunidades",
    "pipeline": "pipeline_comercial",
    "propostas.dashboard": "dashboard_comercial",
    "propostas": "propostas",
    "sucesso_cliente": "sucesso_cliente",
    "parceiros": "parceiros",
    "regras_campanhas": "regras_campanhas",
    "implantacao.index": "implantacao",
    "implantacao.novo": "implantacao",
    "implantacao.visualizar": "implantacao",
    "implantacao.editar": "implantacao",
    "implantacao.excluir": "implantacao",
    "implantacao.visualizar_contrato_operacional": "implantacao",
    "implantacao.vincular_card": "implantacao",
    "implantacao.desvincular_card": "implantacao",
    "implantacao.adicionar_comentario": "implantacao",
    "implantacao.editar_comentario": "implantacao",
    "implantacao.excluir_comentario": "implantacao",
    "implantacao.adicionar_item_checklist": "implantacao",
    "implantacao.aplicar_modelo_checklist": "implantacao",
    "implantacao.atualizar_checklist": "implantacao",
    "implantacao.atualizar_checklist_lote": "implantacao",
    "implantacao.excluir_item_checklist": "implantacao",
    "implantacao.kanban": "kanban_implantacao",
    "implantacao.kanban_colunas": "kanban_implantacao",
    "implantacao.criar_coluna_kanban": "kanban_implantacao",
    "implantacao.editar_coluna_kanban": "kanban_implantacao",
    "implantacao.mover_kanban": "kanban_implantacao",
    "implantacao.licencas_o3web": "licencas_o3web",
    "implantacao.importar_licencas_o3web": "licencas_o3web",
    "implantacao.nova_licenca_o3web": "licencas_o3web",
    "implantacao.editar_licenca_o3web": "licencas_o3web",
    "implantacao.excluir_licenca_o3web": "licencas_o3web",
    "implantacao.faixas_rede": "faixas_rede",
    "implantacao.nova_faixa_rede": "faixas_rede",
    "implantacao.editar_faixa_rede": "faixas_rede",
    "implantacao.excluir_faixa_rede": "faixas_rede",
    "implantacao.cofre_senhas": "cofre_senhas",
    "implantacao.nova_pasta_cofre": "cofre_senhas",
    "implantacao.editar_pasta_cofre": "cofre_senhas",
    "implantacao.excluir_pasta_cofre": "cofre_senhas",
    "implantacao.nova_senha_cofre": "cofre_senhas",
    "implantacao.editar_senha_cofre": "cofre_senhas",
    "implantacao.baixar_anexo_senha_cofre": "cofre_senhas",
    "implantacao.excluir_anexo_senha_cofre": "cofre_senhas",
    "implantacao.revelar_senha_cofre": "cofre_senhas",
    "implantacao.compartilhar_senha_cofre": "cofre_senhas",
    "implantacao.excluir_senha_cofre": "cofre_senhas",
    "implantacao.integracoes_config": "integracoes_tecnicas",
    "implantacao.integracoes_negocio": "integracoes_negocio",
    "implantacao.integracoes_tecnicas": "integracoes_tecnicas",
    "implantacao.nova_integracao_config": "integracoes_tecnicas",
    "implantacao.editar_integracao_config": "integracoes_tecnicas",
    "implantacao.testar_integracao_config": "integracoes_tecnicas",
    "implantacao.revelar_integracao_config_segredo": "integracoes_tecnicas",
    "implantacao.revelar_integracao_ambiente_segredo": "integracoes_tecnicas",
    "implantacao.excluir_integracao_config": "integracoes_tecnicas",
    "infraestrutura.clusters": "clusters",
    "infraestrutura.sincronizar_cluster_proxmox": "clusters",
    "infraestrutura.nodes": "nodes",
    "infraestrutura.sincronizar_proxmox": "nodes",
    "infraestrutura.vincular_cliente_proxmox": "maquinas_virtuais",
    "infraestrutura.maquinas_virtuais": "maquinas_virtuais",
    "infraestrutura.containers": "containers",
    "proxmox_agendamentos.index": "proxmox_agendamentos",
    "proxmox_agendamentos.novo": "proxmox_agendamentos",
    "proxmox_agendamentos.visualizar": "proxmox_agendamentos",
    "proxmox_agendamentos.topologia_vm": "proxmox_agendamentos",
    "proxmox_agendamentos.cancelar": "proxmox_agendamentos",
    "infraestrutura.backups_pbs": "backups_pbs",
    "infraestrutura.novo_escopo_pbs": "backups_pbs",
    "infraestrutura.editar_escopo_pbs": "backups_pbs",
    "infraestrutura.excluir_escopo_pbs": "backups_pbs",
    "infraestrutura.sincronizar_pbs": "backups_pbs",
    "infraestrutura.sincronizar_todos_pbs": "backups_pbs",
    "infraestrutura.atualizar_politicas_pbs": "backups_pbs",
    "infraestrutura.monitoramento_zabbix": "monitoramento_zabbix",
    "infraestrutura.sincronizar_zabbix": "monitoramento_zabbix",
    "infraestrutura.backup_nas": "backup_nas",
    "conhecimentos": "base_conhecimento",
    "wiki": "wiki",
    "o3central.index": "o3central_dashboard",
    "o3central.novo_gateway": "o3central_gateways",
    "o3central.editar_gateway": "o3central_gateways",
    "o3central.detalhe_gateway": "o3central_gateways",
    "o3central.revogar_gateway": "o3central_gateways",
    "o3central.novo_servico": "o3central_servicos",
    "o3central.editar_servico": "o3central_servicos",
    "o3central.detalhe_servico": "o3central_servicos",
    "o3central.terminais": "o3central_terminais",
    "o3central.detalhe_terminal": "o3central_terminais",
    "o3central.atualizar_concessoes_terminal": "o3central_terminais",
    "o3central.revogar_terminal": "o3central_terminais",
    "o3central.excluir_terminal_revogado": "o3central_terminais",
    "o3central.tickets": "o3central_instaladores",
    "o3central.novo_ticket": "o3central_instaladores",
    "o3central.detalhe_ticket": "o3central_instaladores",
    "o3central.revogar_ticket": "o3central_instaladores",
    "o3central.excluir_ticket": "o3central_instaladores",
    "o3central.excluir_gateway_revogado": "o3central_gateways",
    "o3central.status_build_windows": "o3central_instaladores",
    "o3central.baixar_instalador_windows_ticket": "o3central_instaladores",
    "o3central.artefatos_linux": "o3central_instaladores",
    "o3central.artefatos_pfsense": "o3central_instaladores",
    "o3central.baixar_pacote_pfsense_distribuicao": "o3central_instaladores",
    "o3central.baixar_pacote_pfsense_candidato": "o3central_instaladores",
    "o3central.baixar_artefato_linux": "o3central_instaladores",
    "o3central.baixar_artefato_windows": "o3central_instaladores",
    "o3central.configuracoes": "o3central_configuracoes",
    "o3central.revelar_configuracao": "o3central_configuracoes",
    "infraestrutura.sincronizar_backup_nas": "backup_nas",
    "relatorios": "relatorios",
    "configuracoes.usuarios_index": "usuarios_acessos",
    "configuracoes.usuarios_novo": "usuarios_acessos",
    "configuracoes.usuarios_editar": "usuarios_acessos",
    "configuracoes.usuarios_convidar": "usuarios_acessos",
    "configuracoes.usuarios_remover": "usuarios_acessos",
    "configuracoes.usuarios_grupo_mapa_novo": "usuarios_acessos",
    "configuracoes.usuarios_grupo_mapa_editar": "usuarios_acessos",
    "configuracoes.usuarios_grupo_mapa_excluir": "usuarios_acessos",
    "configuracoes.usuarios_perfil_novo": "usuarios_acessos",
    "configuracoes.usuarios_perfil_editar": "usuarios_acessos",
    "configuracoes.usuarios_provedor_novo": "usuarios_acessos",
    "configuracoes.usuarios_provedor_editar": "usuarios_acessos",
    "configuracoes.usuarios_provedor_testar": "usuarios_acessos",
    "configuracoes.email_index": "servicos_email",
    "configuracoes.email_novo": "servicos_email",
    "configuracoes.email_editar": "servicos_email",
    "configuracoes.email_testar": "servicos_email",
    "configuracoes.auditoria": "auditoria",
    "configuracoes.cache_index": "cache_sistema",
    "configuracoes.cache_retencao": "cache_sistema",
    "configuracoes.cache_limpar": "cache_sistema",
    "configuracoes.sincronismos_index": "sincronismos_agendados",
    "configuracoes.sincronismos_salvar": "sincronismos_agendados",
    "configuracoes.sincronismos_executar": "sincronismos_agendados",
    "configuracoes.backups_index": "backups_sistema",
    "configuracoes.backups_salvar": "backups_sistema",
    "configuracoes.backups_executar": "backups_sistema",
    "configuracoes.backups_restaurar": "backups_sistema",
    "configuracoes.backups_download": "backups_sistema",
    "configuracoes.atualizacoes_index": "atualizacoes_sistema",
    "configuracoes.atualizacoes_verificar": "atualizacoes_sistema",
    "configuracoes.atualizacoes_executar": "atualizacoes_sistema",
}

ENDPOINT_PERMISSOES_ALTERNATIVAS = {
    # Implantação pode emitir os tickets necessários para instalar agentes e gateways.
    "o3central.novo_ticket": ("o3central_instaladores", "implantacao"),
    "o3central.tickets": ("o3central_instaladores", "implantacao"),
    "o3central.detalhe_ticket": ("o3central_instaladores", "implantacao"),
    "o3central.status_build_windows": ("o3central_instaladores", "implantacao"),
    "o3central.baixar_instalador_windows_ticket": ("o3central_instaladores", "implantacao"),
    "o3central.baixar_instalador_linux_ticket": ("o3central_instaladores", "implantacao"),
    "o3central.revogar_ticket": ("o3central_instaladores", "implantacao"),
    "o3central.revogar_terminal": ("o3central_terminais", "implantacao"),
    "o3central.revogar_gateway": ("o3central_gateways", "implantacao"),
    "o3central.excluir_ticket": ("o3central_instaladores", "implantacao"),
    "o3central.excluir_terminal_revogado": ("o3central_terminais", "implantacao"),
    "o3central.excluir_gateway_revogado": ("o3central_gateways", "implantacao"),
    "o3central.baixar_artefato_windows": ("o3central_instaladores", "implantacao"),
    "o3central.baixar_artefato_linux": ("o3central_instaladores", "implantacao"),
    "o3central.baixar_pacote_pfsense_distribuicao": ("o3central_instaladores", "implantacao"),
    "o3central.baixar_pacote_pfsense_candidato": ("o3central_instaladores", "implantacao"),
    "o3central.editar_gateway": ("o3central_gateways", "implantacao"),
    "o3central.novo_servico": ("o3central_servicos", "implantacao"),
    "o3central.editar_servico": ("o3central_servicos", "implantacao"),
    "o3central.terminais": ("o3central_terminais", "implantacao"),
    "o3central.detalhe_terminal": ("o3central_terminais", "implantacao"),
    "o3central.atualizar_concessoes_terminal": ("o3central_terminais", "implantacao"),
}

PUBLIC_ENDPOINTS = {
    "static",
    "storage",
    "security_txt",
    "autenticacao.login",
    "autenticacao.login_2fa",
    "autenticacao.reenviar_2fa",
    "autenticacao.esqueci_senha",
    "autenticacao.resetar_senha",
    "autenticacao.logout",
    "configuracoes.usuarios_aceitar_convite",
    "implantacao.acessar_compartilhamento_senha",
    "sucesso_cliente.responder_pesquisa",
    "o3central_api.health",
    "o3central_api.enroll_gateway",
    "o3central_api.enroll_agent",
    "o3central_api.gateway_sync",
    "o3central_api.agent_policy",
    "o3central_api.baixar_pacote_pfsense",
    # These routes are public to the session middleware but require the
    # independent O3CENTRAL_BUILD_WORKER_TOKEN Bearer credential.
    "o3central_api.reivindicar_build_windows",
    "o3central_api.concluir_build_windows",
    "o3central_api.falhar_build_windows",
}

WRITE_ENDPOINT_MARKERS = (
    "adicionar",
    "aplicar",
    "atualizar",
    "convidar",
    "criar",
    "custos",
    "desativar",
    "editar",
    "excluir",
    "importar",
    "iniciar",
    "ler",
    "mover",
    "nova",
    "novo",
    "revelar",
    "sincronizar",
    "testar",
    "upload",
)

FALLBACK_ENDPOINTS = (
    "financeiro.dashboard",
    "financeiro.dashboard_executivo",
    "propostas.dashboard",
    "clientes.index",
    "contatos.index",
    "implantacao.index",
    "infraestrutura.clusters",
    "relatorios.index",
    "configuracoes.usuarios_index",
)

def init_access_control(app):
    @app.before_request
    def verificar_permissao():
        if request.endpoint in PUBLIC_ENDPOINTS:
            return None
        if not _email_sessao():
            return redirect(url_for("autenticacao.login", next=request.full_path if request.query_string else request.path))

        permissao = permissao_endpoint(request.endpoint)
        if not permissao:
            return None
        permissoes = ENDPOINT_PERMISSOES_ALTERNATIVAS.get(request.endpoint, (permissao,))
        if any(
            pode_acessar_endpoint(item, request.endpoint, request.method)
            for item in permissoes
        ):
            return None

        security_logger.warning("Access denied", extra={"operation": "ACESSO_NEGADO"})
        if request.method == "GET":
            flash("Acesso não autorizado para este perfil.", "warning")
            endpoint_fallback = endpoint_fallback_acesso(request.endpoint)
            if endpoint_fallback:
                return redirect(url_for(endpoint_fallback))
        abort(403)

    @app.context_processor
    def contexto_acesso():
        return {
            "pode_acessar": pode_acessar,
            "pode_editar": pode_editar,
            "pode_editar_o3central_instaladores": pode_editar_o3central_instaladores,
            "pode_editar_o3central_gateways": pode_editar_o3central_gateways,
            "pode_editar_o3central_servicos": pode_editar_o3central_servicos,
            "pode_editar_o3central_terminais": pode_editar_o3central_terminais,
            "pode_editar_o3central_configuracoes": pode_editar_o3central_configuracoes,
            "pode_excluir_o3central": pode_excluir_o3central,
            "pode_excluir": pode_excluir,
            "permissao_endpoint": permissao_endpoint,
            "usuario_pode_ver_valores": usuario_pode_ver_valores,
            "usuario_logado": usuario_logado,
            "notificacoes_pendentes": notificacoes_pendentes(),
            "demandas_administrativas_atrasadas": demandas_administrativas_atrasadas(),
        }


def permissao_endpoint(endpoint):
    if not endpoint:
        return None
    if endpoint in ENDPOINT_PERMISSOES:
        return ENDPOINT_PERMISSOES[endpoint]
    prefixo = endpoint.split(".", 1)[0]
    return ENDPOINT_PERMISSOES.get(prefixo)


def pode_acessar(menu_key):
    return menu_key in permissoes_niveis_usuario_atual()


def pode_editar(menu_key):
    return permissoes_niveis_usuario_atual().get(menu_key) == "EDICAO"


def pode_editar_o3central_instaladores():
    return pode_editar("o3central_instaladores") or pode_editar("implantacao")


def pode_editar_o3central_gateways():
    return pode_editar("o3central_gateways") or pode_editar("implantacao")


def pode_editar_o3central_servicos():
    return pode_editar("o3central_servicos") or pode_editar("implantacao")


def pode_editar_o3central_terminais():
    return pode_editar("o3central_terminais") or pode_editar("implantacao")


def pode_editar_o3central_configuracoes():
    return pode_editar("o3central_configuracoes")


def pode_excluir_o3central():
    # Implantação corresponde à equipe de infraestrutura que opera o O3Central.
    return session.get("usuario_perfil") == "ADMIN" or pode_editar("implantacao")


def pode_acessar_endpoint(menu_key, endpoint, method):
    if menu_key == "administrativo" and session.get("usuario_perfil") == ADMINISTRATIVO_COLABORADOR:
        bloqueados = ("administrativo.nova_demanda", "administrativo.editar", "administrativo.cancelar", "administrativo.reagendar", "administrativo.editar_comentario", "administrativo.excluir_comentario")
        permitidos_especiais = ("administrativo.comentar", "administrativo.ler_notificacao", "administrativo.ler_todas_notificacoes")
        if endpoint in bloqueados:
            return False
        if endpoint in permitidos_especiais:
            return True
    nivel = permissoes_niveis_usuario_atual().get(menu_key)
    if not nivel:
        return False
    if endpoint_requer_exclusao(endpoint) and not pode_excluir():
        if endpoint not in ENDPOINTS_EXCLUSAO_COM_EDICAO or nivel != "EDICAO":
            return False
    if nivel == "EDICAO":
        return True
    return not endpoint_requer_edicao(endpoint, method)


def endpoint_fallback_acesso(endpoint_atual=None):
    endpoints = []
    dashboard_principal = session.get("usuario_dashboard_principal")
    if dashboard_principal:
        endpoints.append(dashboard_principal)
    endpoints.extend(FALLBACK_ENDPOINTS)

    for endpoint in endpoints:
        if not endpoint or endpoint == endpoint_atual:
            continue
        permissao = permissao_endpoint(endpoint)
        if not permissao:
            continue
        if pode_acessar_endpoint(permissao, endpoint, "GET"):
            return endpoint
    return None


def endpoint_requer_exclusao(endpoint):
    nome = (endpoint or "").split(".")[-1].lower()
    return any(marcador in nome for marcador in MARCADORES_ENDPOINT_EXCLUSAO)


def pode_excluir():
    return session.get("usuario_perfil") in PERFIS_COM_EXCLUSAO


def endpoint_requer_edicao(endpoint, method):
    if method not in ("GET", "HEAD", "OPTIONS"):
        return True
    nome = (endpoint or "").split(".")[-1]
    return any(marker in nome for marker in WRITE_ENDPOINT_MARKERS)


def usuario_logado():
    email = _email_sessao()
    return _buscar_usuario(email) if email else None


def usuario_pode_ver_valores():
    email = _email_sessao()
    if not email:
        return True
    usuario = _buscar_usuario(email)
    if not usuario or usuario.get("perfil_codigo") == "ADMIN":
        return True
    return bool(usuario.get("mostrar_valores"))


def permissoes_usuario_atual():
    return frozenset(permissoes_niveis_usuario_atual().keys())


def permissoes_niveis_usuario_atual():
    wiki_habilitada = bool(current_app.config.get("WIKI_ENABLED", False))
    email = _email_sessao()
    if not email:
        permissoes = {menu_key: "EDICAO" for menu_key in TODAS_PERMISSOES}
        permissoes.pop("wiki", None)
        return permissoes

    usuario = _buscar_usuario(email)
    if not usuario or usuario.get("status") != "ATIVO":
        return {}
    if usuario.get("perfil_codigo") == "ADMIN":
        permissoes = {menu_key: "EDICAO" for menu_key in TODAS_PERMISSOES}
        if not wiki_habilitada:
            permissoes.pop("wiki", None)
        return permissoes
    acesso_wiki = wiki_habilitada and bool(int(usuario.get("acesso_wiki") or 0))
    permissoes = {
        item["menu_key"]: item.get("nivel_acesso") or "LEITURA"
        for item in AuthRepository.listar_menu_keys_usuario(email)
    }
    if not acesso_wiki:
        permissoes.pop("wiki", None)
    return permissoes


def notificacoes_pendentes():
    usuario_id = session.get("usuario_id")
    if not usuario_id:
        return 0
    try:
        from app.repositories.administrativo_repository import AdministrativoRepository
        return AdministrativoRepository.contar_notificacoes(usuario_id)
    except Exception:
        return 0


def demandas_administrativas_atrasadas():
    if not has_request_context():
        return 0
    usuario_id = session.get("usuario_id")
    if not usuario_id:
        return 0
    try:
        from app.repositories.administrativo_repository import AdministrativoRepository
        return AdministrativoRepository.contar_demandas_atrasadas(usuario_id)
    except Exception:
        return 0


def _email_sessao():
    for chave in ("usuario_email", "email", "user_email", "login_email"):
        valor = session.get(chave)
        if valor:
            return str(valor).strip().lower()
    return None


def _buscar_usuario(email):
    return AuthRepository.buscar_usuario_por_email_com_perfil(email)
