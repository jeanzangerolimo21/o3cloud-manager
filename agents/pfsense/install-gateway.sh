#!/bin/sh
set -eu

bundle=""
replace=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --bundle)
            [ "$#" -ge 2 ] || { echo 'Uso: install-gateway.sh --bundle /caminho/enrollment.json [--replace]' >&2; exit 2; }
            bundle="$2"; shift 2 ;;
        --replace) replace=1; shift ;;
        *) echo 'Uso: install-gateway.sh --bundle /caminho/enrollment.json [--replace]' >&2; exit 2 ;;
    esac
done

[ "$(id -u)" -eq 0 ] || { echo 'Execute como root no pfSense.' >&2; exit 1; }
[ -n "$bundle" ] && [ -f "$bundle" ] && [ ! -L "$bundle" ] || { echo 'Bundle de enrollment não encontrado.' >&2; exit 1; }
[ -x /usr/local/sbin/o3central-gateway ] || { echo 'Instale primeiro o pacote O3Cloud Central para pfSense.' >&2; exit 1; }
if ! pw groupshow _o3central_gateway >/dev/null 2>&1; then
    pw groupadd _o3central_gateway
fi
if ! pw usershow _o3central_gateway >/dev/null 2>&1; then
    pw useradd _o3central_gateway -g _o3central_gateway -d /nonexistent -s /usr/sbin/nologin -w no
fi
install -d -m 0700 -o _o3central_gateway -g _o3central_gateway /usr/local/etc/o3cloudcentral
set -- enroll --bundle "$bundle"
if [ "$replace" -eq 1 ]; then
    set -- "$@" --replace
fi
/usr/local/sbin/o3central-gateway "$@"
chown -R _o3central_gateway:_o3central_gateway /usr/local/etc/o3cloudcentral
find /usr/local/etc/o3cloudcentral -type f -exec chmod 0600 {} +
sysrc o3central_gateway_enable=YES
service o3central_gateway start
echo 'Enrollment do gateway concluído.'
