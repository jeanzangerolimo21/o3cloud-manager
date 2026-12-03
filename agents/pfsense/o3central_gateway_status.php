<?php
/*
 * O3Cloud Central Gateway status. Read-only page; process controls remain in
 * the pfSense Services page, which applies the platform's normal CSRF checks.
 * ##|+PRIV
 * ##|*IDENT=page-services-o3central-gateway
 * ##|*NAME=Services: O3Cloud Central Gateway
 * ##|*DESCR=Estado do gateway O3Cloud Central
 * ##|*MATCH=o3central_gateway_status.php*
 * ##|-PRIV
 */
require_once('guiconfig.inc');
require_once('/usr/local/pkg/o3central-gateway.inc');
$pgtitle = [gettext('Services'), 'O3Cloud Central Gateway'];
include('head.inc');
$state = o3cg_state();
$labels = ['running' => 'Em execução', 'stopped' => 'Parado', 'unknown' => 'Estado não confirmado'];
$colors = ['running' => 'success', 'stopped' => 'danger', 'unknown' => 'warning'];
?>
<div class="panel panel-default">
  <div class="panel-heading"><h2 class="panel-title">O3Cloud Central Gateway</h2></div>
  <div class="panel-body">
    <p>Serviço <span class="label label-<?=htmlspecialchars($colors[$state], ENT_QUOTES)?>"><?=htmlspecialchars($labels[$state], ENT_QUOTES)?></span></p>
    <p>O estado e os controles de iniciar/parar ficam em <a href="/status_services.php">Status → Services</a>.</p>
    <p>O cadastro, o endpoint e as concessões são consultados no painel O3Cloud Central.</p>
  </div>
</div>
<?php include('foot.inc'); ?>
