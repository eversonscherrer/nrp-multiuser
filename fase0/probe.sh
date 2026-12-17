#!/bin/zsh
# Fase 0, item 1: o que o NRP permite para controle de taxa?
#   - o admission aceita NET_ADMIN?
#   - tc qdisc (fq maxrate, tbf) funciona dentro do pod?
#   - o iperf3 da imagem tem --fq-rate / -b (alternativa sem privilegio)?
# Uso: NS=<namespace> ./probe.sh
set -u
export PATH=/opt/homebrew/bin:$PATH
NS=${NS:-experiment-01}; POD=scinet-probe-caps
cd ${0:A:h}
OUT=../results/fase0-probe-$(date +%Y%m%d-%H%M%S).txt
k() { kubectl -n $NS "$@"; }
x() { echo "\n\$ $*"; k exec $POD -- sh -c "$*" 2>&1; echo "[exit $?]"; }

{
echo "== probe de capabilities | ns=$NS | $(date)"
if k apply -f probe-caps.yaml 2>&1; then
  echo "NET_ADMIN: aceito pelo admission"
else
  echo "NET_ADMIN: RECUSADO pelo admission -> tentando sem capability"
  sed '/securityContext/,/capabilities/d' probe-caps.yaml | k apply -f -
fi
k wait --for=condition=Ready pod/$POD --timeout=300s
echo "node: $(k get pod $POD -o jsonpath='{.spec.nodeName}')"
x "grep -E 'Cap(Eff|Bnd)' /proc/self/status"
x "iperf3 --version | head -1"
x "iperf3 --help 2>&1 | grep -E 'fq-rate|--bitrate|--pacing' "
x "ip -br link"
x "tc qdisc show dev eth0"
x "tc qdisc replace dev eth0 root fq maxrate 500mbit && tc -s qdisc show dev eth0"
x "tc qdisc replace dev eth0 root tbf rate 500mbit burst 1mbit latency 50ms && tc qdisc show dev eth0"
x "tc qdisc del dev eth0 root"
x "ss -ti | head -5"
} 2>&1 | tee $OUT
k delete pod $POD --wait=false
echo "\nResultado em ${OUT:A}"
