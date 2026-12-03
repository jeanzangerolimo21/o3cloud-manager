<?php
function o3cg_state() {
    $pidfile = '/var/run/o3central-gateway.pid';
    clearstatcache(true, $pidfile);
    if (!file_exists($pidfile) && !is_link($pidfile)) { return 'stopped'; }
    if (is_link($pidfile) || !is_file($pidfile)) { return 'unknown'; }
    $pid = trim((string)@file_get_contents($pidfile));
    if (!preg_match('/^[0-9]{1,10}$/D', $pid) || (int)$pid <= 1) { return 'unknown'; }
    $cmd = [];
    exec('/bin/ps -ww -p ' . escapeshellarg($pid) . ' -o command= 2>/dev/null', $cmd, $rc);
    if ($rc === 1 && !$cmd) { return 'stopped'; }
    if ($rc !== 0 || count($cmd) !== 1) { return 'unknown'; }
    $pattern = '~^/usr/local/libexec/o3cloudcentral/runtime/bin/python3[.]12 -B /usr/local/libexec/o3cloudcentral/app/o3central_gateway[.]py run$~D';
    return preg_match($pattern, trim($cmd[0])) === 1 ? 'running' : 'unknown';
}

?>
