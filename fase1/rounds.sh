#!/bin/zsh
# Fase 1: rodadas com 1, 5 e 10 usuários entre dois sites do NRP.
#
# Usuário i usa a porta 5200+i e fica no par de pods ceil(i / USERS_PER_POD): cliente no
# lado A, servidor no lado B, cada pod com um sidecar de telemetria (lib/collector.py).
# Vários usuários podem dividir um pod porque o fq aplica maxrate a CADA fluxo: cada
# usuário continua com seu próprio limite na borda. Para cada escala e repetição roda
# duas rodadas intercaladas:
#   free    tc fq sem teto                    (contenção livre)
#   limited tc fq maxrate = LIMIT_TOTAL / N   (limite por fluxo na borda)
# A única diferença entre as duas é o teto: o qdisc fq está presente nas duas.
#
# Uso:  NS=experiment-01 IPERF_OPTS=-Z ./fase1/rounds.sh
#       SCALES="5" REPS=1 DUR=10 PAUSE=5 ./fase1/rounds.sh      # teste rápido
#       DRY_RUN=1 ./fase1/rounds.sh                             # só imprime os manifests
set -u
export PATH=/opt/homebrew/bin:$PATH
cd ${0:A:h}/..

NS=${NS:-experiment-01}
SCALES=(${=SCALES:-1 5 10})
REPS=${REPS:-3}
DUR=${DUR:-30}                       # s por rodada
PAUSE=${PAUSE:-20}                   # s entre rodadas
LIMIT_TOTAL=${LIMIT_TOTAL:-5000}     # Mbit/s divididos entre os usuários na rodada limited
USERS_PER_POD=${USERS_PER_POD:-5}
CLIENT_CPU=${CLIENT_CPU:-1}          # cores por container iperf3 cliente (0.5 estrangulou: 5 fluxos em rajada estouram a cota CFS)
SERVER_CPU=${SERVER_CPU:-1}          # cores por container iperf3 servidor (5 usuários usaram <= 0.53)
INTERVAL=${INTERVAL:-1.0}            # período do coletor, s
IPERF_OPTS=${IPERF_OPTS:-}           # extra p/ o cliente, ex. "-Z" (zerocopy, menos CPU)
CLIENT_NODES=(${(s:,:)${CLIENT_NODES:-pas.salt.net.internet2.edu}})   # lado A (envia)
SERVER_NODES=(${(s:,:)${SERVER_NODES:-k8s-gen4-07.ultralight.org}})   # lado B (recebe)
PORT_BASE=5201
IMAGE=nicolaka/netshoot
RUNID=${RUNID:-$(date +%m%d-%H%M)}
RAW=raw/$RUNID; OUT=results/run-$RUNID.json
mkdir -p $RAW/telemetry

k() { kubectl -n $NS "$@"; }
log() { print -P "%D{%H:%M:%S} $*" | tee -a $RAW/log.txt; }
pp() { printf %02d $1; }                                   # 2 -> "02"
pod_of() { pp $(( ($1 - 1) / USERS_PER_POD + 1 )); }        # usuário -> número do pod

cleanup() { [[ -n ${DRY_RUN:-} ]] || k delete pods -l scinet-run=$RUNID --wait=false >/dev/null 2>&1; }
trap cleanup EXIT INT TERM

# pod <name> <role client|server> <node> <scale-label> <deadline-s> <ports> [peer-ip]
pod() {
  local name=$1 role=$2 node=$3 lbl=$4 ttl=$5 ports=$6 peer=${7:-}
  local cmd caps="" cpu
  if [[ $role == server ]]; then
    cmd="[\"sh\", \"-c\", \"for p in $ports; do iperf3 -s -p \$p --idle-timeout 60 & done; wait\"]"
    cpu=$SERVER_CPU
  else
    cmd="[\"sleep\", \"$ttl\"]"; cpu=$CLIENT_CPU
    caps='
    securityContext: {capabilities: {add: ["NET_ADMIN"]}}'
  fi
  cat <<EOF
---
apiVersion: v1
kind: Pod
metadata:
  name: $name
  labels: {app: scinet, scinet-run: "$RUNID", scinet-scale: "$lbl", role: $role}
  annotations: {scinet/ports: "$ports"}
spec:
  nodeSelector: {kubernetes.io/hostname: $node}
  restartPolicy: Never
  activeDeadlineSeconds: $ttl
  shareProcessNamespace: true
  volumes:
  - {name: collector, configMap: {name: scinet-collector}}
  - {name: data, emptyDir: {}}
  containers:
  - name: iperf
    image: $IMAGE
    command: $cmd$caps
    resources:
      requests: {cpu: "$cpu", memory: 1Gi}
      limits:   {cpu: "$cpu", memory: 1Gi}
  - name: telemetry
    image: $IMAGE
    command: ["python3", "/opt/scinet/collector.py"]
    env:
    - {name: INTERVAL, value: "$INTERVAL"}
    - {name: PEER, value: "$peer"}
    - name: NODE_NAME
      valueFrom: {fieldRef: {fieldPath: spec.nodeName}}
    securityContext: {capabilities: {add: ["NET_ADMIN"]}}   # same caps as iperf: lets it read that container's cgroup
    volumeMounts:
    - {name: collector, mountPath: /opt/scinet}
    - {name: data, mountPath: /data}
    resources:
      requests: {cpu: 250m, memory: 256Mi}
      limits:   {cpu: 250m, memory: 256Mi}
EOF
}

ports_of_pod() {   # <pod-number> <N>: portas dos usuários desse pod
  local q=$1 n=$2 i out=()
  for i in {1..$n}; do [[ $(pod_of $i) == $(pp $q) ]] && out+=($(( PORT_BASE + i - 1 ))); done
  print -- $out
}

wait_ready() {   # <label-selector>
  if ! k wait --for=condition=Ready pod -l $1 --timeout=${WAIT_S:-300}s >/dev/null; then
    log "pods não ficaram Ready em ${WAIT_S:-300} s:"
    k get pods -l $1 -o wide | tee -a $RAW/log.txt
    k get events --field-selector reason=FailedScheduling --sort-by=.lastTimestamp | tail -5 | tee -a $RAW/log.txt
    exit 1
  fi
}

# round <N> <prefix> <mode> <rep> <rate-or-0>
round() {
  local n=$1 p=$2 mode=$3 rep=$4 rate=$5 dir=$RAW/n$1/$3-r$4 i q u
  mkdir -p $dir
  # del + add: "tc qdisc replace ... fq" sem maxrate MANTÉM o maxrate anterior
  local want=$(( rate * 125000 )) got   # tc -j informa maxrate em bytes/s
  for q in {1..$NPODS}; do
    if [[ $rate == 0 ]]; then
      k exec $p-c$(pp $q) -c iperf -- sh -c "tc qdisc del dev eth0 root 2>/dev/null; tc qdisc add dev eth0 root fq"
    else
      k exec $p-c$(pp $q) -c iperf -- sh -c "tc qdisc del dev eth0 root 2>/dev/null; tc qdisc add dev eth0 root fq maxrate ${rate}mbit"
    fi
    got=$(k exec $p-c$(pp $q) -c iperf -- tc -j qdisc show dev eth0 | python3 -c 'import json,sys; q=[x for x in json.load(sys.stdin) if x.get("root")][0]; print(q.get("kind"), (q.get("options") or {}).get("maxrate", 0))')
    if [[ $got != "fq $want" ]]; then
      log "ERRO: c$(pp $q) qdisc '$got', esperado 'fq $want' — abortando"; exit 1
    fi
  done
  local t0=$(( $(k exec $p-c01 -c iperf -- date +%s) + 8 ))   # relógio do pod; todos partem juntos
  log "n=$n $mode rep=$rep rate=${rate}M t0=$t0"
  # o JSON vai para um arquivo no pod: o stream do kubectl exec às vezes cai e perde a saída
  local tag=$mode-r$rep
  for i in {1..$n}; do
    u=$(pp $i); q=$(pod_of $i)
    k exec $p-c$q -c iperf -- sh -c \
      "while [ \$(date +%s) -lt $t0 ]; do sleep 0.1; done; exec iperf3 -c ${SIP[$q]} -p $(( PORT_BASE + i - 1 )) -t $DUR -J --connect-timeout 5000 --logfile /tmp/u$u-$tag.json $IPERF_OPTS" \
      > /dev/null 2>$dir/u$u.err &
  done
  wait
  sleep 2
  for i in {1..$n}; do
    u=$(pp $i); q=$(pod_of $i)
    for try in 1 2 3; do
      k exec $p-c$q -c iperf -- cat /tmp/u$u-$tag.json > $dir/u$u.json 2>>$dir/u$u.err && [[ -s $dir/u$u.json ]] && break
      sleep 2
    done
  done
  print "$n\t$mode\t$rep\t$rate\t$t0\t$(( t0 + DUR ))\t$dir" >> $RAW/rounds.tsv
}

if [[ -n ${DRY_RUN:-} ]]; then
  pod sn-$RUNID-n5-s01 server ${SERVER_NODES[1]} n5 600 "$(ports_of_pod 1 5)"
  pod sn-$RUNID-n5-c01 client ${CLIENT_NODES[1]} n5 600 "$(ports_of_pod 1 5)" 10.0.0.1
  exit 0
fi

k create configmap scinet-collector --from-file=collector.py=lib/collector.py --dry-run=client -o yaml | k apply -f - >/dev/null
log "run $RUNID ns=$NS scales=(${SCALES[*]}) reps=$REPS dur=${DUR}s limit_total=${LIMIT_TOTAL}M users/pod=$USERS_PER_POD cpu=c$CLIENT_CPU/s$SERVER_CPU opts='$IPERF_OPTS'"
log "clientes: ${CLIENT_NODES[*]}  servidores: ${SERVER_NODES[*]}"

for N in $SCALES; do
  P=sn-$RUNID-n$N
  NPODS=$(( (N + USERS_PER_POD - 1) / USERS_PER_POD ))
  TTL=$(( REPS * 2 * (DUR + PAUSE + 30) + 600 ))
  typeset -A SIP; SIP=()

  # servidores primeiro: os clientes precisam do IP para o ping do sidecar
  { for q in {1..$NPODS}; do pod $P-s$(pp $q) server ${SERVER_NODES[$(( (q-1) % ${#SERVER_NODES} + 1 ))]} n$N $TTL "$(ports_of_pod $q $N)"; done } | k apply -f - >/dev/null
  wait_ready "scinet-run=$RUNID,scinet-scale=n$N,role=server"
  for q in {1..$NPODS}; do SIP[$(pp $q)]=$(k get pod $P-s$(pp $q) -o jsonpath='{.status.podIP}'); done
  { for q in {1..$NPODS}; do pod $P-c$(pp $q) client ${CLIENT_NODES[$(( (q-1) % ${#CLIENT_NODES} + 1 ))]} n$N $TTL "$(ports_of_pod $q $N)" ${SIP[$(pp $q)]}; done } | k apply -f - >/dev/null
  wait_ready "scinet-run=$RUNID,scinet-scale=n$N,role=client"
  log "n=$N: $NPODS par(es) de pods prontos"
  sleep 6   # alguns segundos de ping com o caminho ocioso antes da primeira rodada

  for rep in {1..$REPS}; do
    if (( rep % 2 )); then order=(free limited); else order=(limited free); fi
    for mode in $order; do
      [[ $mode == free ]] && rate=0 || rate=$(( LIMIT_TOTAL / N ))
      round $N $P $mode $rep $rate
      sleep $PAUSE
    done
  done

  # telemetria de todos os pods da escala, depois um registro por rodada
  for pn in $(k get pods -l scinet-run=$RUNID,scinet-scale=n$N -o name); do
    k exec ${pn#pod/} -c telemetry -- cat /data/telemetry.jsonl > $RAW/telemetry/${pn#pod/}.jsonl
  done
  grep "^$N	" $RAW/rounds.tsv | while IFS=$'\t' read n mode rep rate t0 t1 dir; do
    args=(); for f in $dir/u*.json; do args+=(${${f:t}%.json}=$f); done
    python3 lib/nrp_results.py --kind n$n-$mode --out $OUT \
      --meta run=$RUNID --meta rep=$rep --meta rate_mbit_per_user=$rate --meta dur_s=$DUR \
      --meta iperf_opts="$IPERF_OPTS" --meta users_per_pod=$USERS_PER_POD \
      --meta client_cpu=$CLIENT_CPU --meta server_cpu=$SERVER_CPU \
      --meta clients="${(j:,:)CLIENT_NODES}" --meta servers="${(j:,:)SERVER_NODES}" \
      --telemetry $RAW/telemetry --pod-prefix $P --window $t0 $t1 \
      --users-per-pod $USERS_PER_POD --client-cpu $CLIENT_CPU --server-cpu $SERVER_CPU \
      $args | head -1 | tee -a $RAW/log.txt
  done
  k delete pods -l scinet-run=$RUNID,scinet-scale=n$N --wait=true --timeout=180s >/dev/null
done
log "fim: $OUT"
