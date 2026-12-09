import os

import click
from flask.cli import with_appcontext

from app.configuracoes.auth_service import AuthConfigService


@click.command("bootstrap-admin")
@click.option("--email", envvar="O3_BOOTSTRAP_ADMIN_EMAIL", help="E-mail do administrador inicial.")
@click.option("--name", "nome", envvar="O3_BOOTSTRAP_ADMIN_NAME", default="Administrador", show_default=True, help="Nome do administrador inicial.")
@click.option("--login", envvar="O3_BOOTSTRAP_ADMIN_LOGIN", help="Login alternativo. Usa o e-mail se vazio.")
@click.option("--password", "senha", envvar="O3_BOOTSTRAP_ADMIN_PASSWORD", help="Senha inicial. Pode vir de O3_BOOTSTRAP_ADMIN_PASSWORD.")
@click.option("--force", is_flag=True, help="Permite promover/atualizar o usuário informado mesmo já existindo ADMIN ativo.")
def bootstrap_admin_command(email, nome, login, senha, force):
    """Cria ou promove o primeiro administrador local de forma controlada."""
    if not senha:
        senha = click.prompt("Senha inicial", hide_input=True, confirmation_prompt=True)
    try:
        resultado = AuthConfigService.bootstrap_admin(
            nome=nome,
            email=email,
            login=login,
            senha=senha,
            permitir_atualizar=force,
        )
    except ValueError as erro:
        raise click.ClickException(str(erro)) from erro
    click.echo(f"{resultado['acao']}: usuário #{resultado['usuario_id']} ({resultado['email']})")


def init_cli(app):
    app.cli.add_command(bootstrap_admin_command)
    app.cli.add_command(relatorios_processar_jobs_command)
    app.cli.add_command(sincronismos_processar_agendados_command)
    app.cli.add_command(sincronismos_executar_worker_command)
    app.cli.add_command(backups_processar_agendados_command)
    app.cli.add_command(aso_processar_lembretes_command)
    app.cli.add_command(operacao_alertas_enviar_command)
    app.cli.add_command(reajustes_processar_alertas_command)
    app.cli.add_command(proxmox_agendamentos_processar_command)
    app.cli.add_command(o3central_pki_init_command)
    app.cli.add_command(o3central_pki_status_command)
    app.cli.add_command(o3central_jobs_command)
    app.cli.add_command(auditoria_processar_retencao_command)


@click.command("auditoria-processar-retencao")
@with_appcontext
@click.option("--limite", default=100, show_default=True, help="Máximo de eventos enviados ao destino externo por execução.")
def auditoria_processar_retencao_command(limite):
    """Envia eventos pendentes por GELF HTTPS ou aplica a retenção local configurada."""
    from app.configuracoes.auditoria_retencao_service import AuditoriaRetencaoService
    try:
        resultado = AuditoriaRetencaoService.processar(limite)
    except Exception as erro:
        raise click.ClickException(f"Falha ao processar retenção da auditoria: {type(erro).__name__}") from erro
    click.echo("Auditoria: " + ", ".join(f"{chave}={valor}" for chave, valor in resultado.items()))


@click.command("o3central-pki-init")
@with_appcontext
def o3central_pki_init_command():
    """Inicializa a CA operacional do O3Central sem sobrescrever material existente."""
    from flask import current_app
    from app.o3central.pki_service import O3CentralPkiError, O3CentralPkiService
    from app.o3central.settings_service import O3CentralSettingsError, O3CentralSettingsService

    try:
        O3CentralSettingsService.apply(current_app.config)
        resultado = O3CentralPkiService.inicializar_ca(current_app.config["O3CENTRAL_PKI_PATH"])
    except (O3CentralPkiError, O3CentralSettingsError) as erro:
        raise click.ClickException(str(erro)) from erro
    click.echo(f"CA O3Central criada. Fingerprint SHA-256: {resultado['fingerprint']}")


@click.command("o3central-pki-status")
@with_appcontext
def o3central_pki_status_command():
    """Valida existência, algoritmo, correspondência e validade da CA O3Central."""
    from flask import current_app
    from app.o3central.pki_service import O3CentralPkiError, O3CentralPkiService
    from app.o3central.settings_service import O3CentralSettingsError, O3CentralSettingsService

    try:
        O3CentralSettingsService.apply(current_app.config)
        _, certificado = O3CentralPkiService.carregar_ca(current_app.config["O3CENTRAL_PKI_PATH"])
    except (O3CentralPkiError, O3CentralSettingsError) as erro:
        raise click.ClickException(str(erro)) from erro
    click.echo(f"CA O3Central válida até {certificado.not_valid_after_utc.isoformat()}.")


@click.command("o3central-processar-jobs")
@with_appcontext
def o3central_jobs_command():
    """Expira tickets, atualiza presença e remove controles temporários expirados."""
    from app.o3central.service import O3CentralService
    from flask import current_app
    from app.o3central.settings_service import O3CentralSettingsError, O3CentralSettingsService

    try:
        O3CentralSettingsService.apply(current_app.config)
    except O3CentralSettingsError as erro:
        raise click.ClickException(str(erro)) from erro
    resultado = O3CentralService.processar_jobs_operacionais()
    click.echo("O3Central: " + ", ".join(f"{chave}={valor}" for chave, valor in resultado.items()))


@click.command("relatorios-processar-jobs")
@with_appcontext
@click.option("--limite", default=1, show_default=True, help="Quantidade maxima de jobs pendentes para processar.")
def relatorios_processar_jobs_command(limite):
    """Processa jobs pendentes de relatorios em segundo plano."""
    from app.relatorios.service import RelatorioService

    resultados = RelatorioService.processar_jobs(limite)
    if not resultados:
        click.echo("Nenhum job pendente.")
        return
    for resultado in resultados:
        click.echo(resultado)

@click.command("sincronismos-processar-agendados")
@with_appcontext
@click.option("--limite", default=5, show_default=True, help="Quantidade maxima de sincronismos pendentes para processar.")
def sincronismos_processar_agendados_command(limite):
    """Processa sincronismos agendados pendentes."""
    from app.configuracoes.sincronismos_service import SincronismosAgendadosService

    resultados = SincronismosAgendadosService.processar_pendentes(limite)
    if not resultados:
        click.echo("Nenhum sincronismo pendente.")
        return
    for resultado in resultados:
        click.echo(resultado)
@click.command("sincronismos-executar-worker")
@with_appcontext
@click.option("--execucao-id", required=True, type=int, help="ID da execucao de sincronismo a processar.")
def sincronismos_executar_worker_command(execucao_id):
    """Executa uma execucao de sincronismo ja registrada."""
    from app.configuracoes.sincronismos_service import SincronismosAgendadosService

    click.echo(SincronismosAgendadosService.executar_worker(execucao_id))


@click.command("backups-processar-agendados")
@with_appcontext
@click.option("--limite", default=1, show_default=True, help="Quantidade maxima de backups pendentes para processar.")
def backups_processar_agendados_command(limite):
    """Processa backups agendados pendentes."""
    from app.configuracoes.backup_service import BackupSistemaService

    resultados = BackupSistemaService.processar_pendentes(limite)
    if not resultados:
        click.echo("Nenhum backup pendente.")
        return
    for resultado in resultados:
        click.echo(resultado)


@click.command("aso-processar-lembretes")
@with_appcontext
@click.option("--limite", default=20, show_default=True, help="Quantidade maxima de lembretes ASO pendentes para processar.")
def aso_processar_lembretes_command(limite):
    """Envia e-mails de lembrete de ASO na antecedencia configurada."""
    from app.administrativo.aso_service import AdministrativoAsoService

    resultados = AdministrativoAsoService.processar_lembretes_email(limite)
    if not resultados:
        click.echo("Nenhum lembrete ASO pendente.")
        return
    for resultado in resultados:
        click.echo(resultado)


@click.command("operacao-alertas-enviar")
@with_appcontext
@click.option("--limite", default=20, show_default=True, help="Quantidade maxima de usuarios para processar.")
@click.option("--forcar", is_flag=True, help="Envia para usuarios habilitados ignorando periodicidade/horario.")
def operacao_alertas_enviar_command(limite, forcar):
    """Envia alertas criticos de operacao por e-mail."""
    from app.infraestrutura.alertas_operacao_service import AlertasOperacaoService

    resultados = AlertasOperacaoService.processar_pendentes(limite=limite, forcar=forcar)
    for resultado in resultados:
        click.echo(resultado)


@click.command("reajustes-processar-alertas")
@with_appcontext
def reajustes_processar_alertas_command():
    """Processa alertas de reajustes contratuais."""
    from app.financeiro.reajuste_service import ReajusteContratoService

    resultado = ReajusteContratoService.processar_alertas("cron")
    click.echo(
        "Verificacao de reajustes: {} alerta(s), {} e-mail(s).".format(
            resultado.get("criados", 0), resultado.get("emails", 0)
        )
    )
    for mensagem in resultado.get("mensagens", [])[:50]:
        click.echo(mensagem)


@click.command("proxmox-agendamentos-processar")
@with_appcontext
@click.option("--limite", default=5, show_default=True, help="Quantidade maxima de agendamentos Proxmox vencidos para processar.")
def proxmox_agendamentos_processar_command(limite):
    """Processa upgrades agendados de CPU/memoria no Proxmox."""
    from app.infraestrutura.agendamentos.executor import ProxmoxAgendamentoExecutor

    resultados = ProxmoxAgendamentoExecutor.processar_pendentes(limite)
    if not resultados:
        click.echo("Nenhum agendamento Proxmox pendente.")
        return
    for resultado in resultados:
        click.echo(resultado)
